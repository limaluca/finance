"""Screenshot ingestion shared by the web upload and the Telegram bot.

The `/upload` route and `finance bot` must produce the same batch from the same
image, or a screenshot imported one way would behave differently from the other.
The OCR, parsing, duplicate checks and save rules therefore live here, and the
routes stay thin.
"""

import json
import uuid
from datetime import date
from pathlib import Path

from . import (categorize as categorize_mod, config, db, dedupe, itau_parser,
               ocr, parsing, statement)

UPLOAD_TEMPLATES_SETTING = "enabled_upload_templates"
UPLOAD_TEMPLATES = {
    "itau": "Fatura do cartão Itaú",
    "inter": "Capturas do Inter (notificações e lista de fatura)",
    "c6": "Fatura do cartão C6",
    "wallet": "Lista de transações da Carteira da Apple",
}
DEFAULT_TEMPLATES = {"itau", "inter", "c6"}

# A reader that only matches one bank's layout can set the card with confidence.
# Wallet and generic readers can read any card, so they leave the card to review.
CONFIDENT_BANKS = {
    "itau": "Itaú",
    "itau-timeline": "Itaú",
    "c6": "C6",
    "statement": "Inter",
    "notification": "Inter",
}
ALLOWED_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".heic", ".heif"}


def enabled_upload_templates() -> set[str]:
    """Which screenshot readers the user enabled in Settings."""
    stored = db.get_setting(UPLOAD_TEMPLATES_SETTING)
    if stored is None:
        return set(DEFAULT_TEMPLATES)
    try:
        values = json.loads(stored)
    except (TypeError, json.JSONDecodeError):
        return set(DEFAULT_TEMPLATES)
    return {value for value in values if value in UPLOAD_TEMPLATES}


def _detected_bank(parsed: list) -> str | None:
    """The card a layout-specific reader proves, or None when it is not sure."""
    formats = {tx.source_format for tx in parsed}
    if not formats:
        return None
    banks = {CONFIDENT_BANKS.get(fmt) for fmt in formats}
    if len(banks) != 1 or None in banks:
        return None
    bank = banks.pop()
    return bank if bank in db.card_banks() else None


def ingest_images(items: list[dict], engine: str | None = None,
                  reference: date | None = None,
                  batch_id: str | None = None,
                  card: str | None = None) -> dict:
    """Read screenshots into one pending batch.

    `items` is a list of `{"filename", "original_name", "payload"}`. Nothing is
    saved as a transaction here; the batch waits for confirmation. `card` is the
    bank the screenshots came from; without it the batch waits for a card to be
    picked on the approval page.
    """
    batch_id = batch_id or uuid.uuid4().hex
    failures: list[str] = []
    pending: list[dict] = []
    enabled = enabled_upload_templates()

    for index, item in enumerate(items):
        payload = item.get("payload") or b""
        name = item.get("original_name") or item.get("filename") or "screenshot"
        if not payload:
            failures.append(f"{name}: arquivo vazio")
            continue
        if len(payload) > config.MAX_UPLOAD_BYTES:
            limit = config.MAX_UPLOAD_BYTES // (1024 * 1024)
            failures.append(f"{name}: maior que {limit} MB")
            continue

        suffix = Path(name).suffix.lower() or ".png"
        if suffix not in ALLOWED_SUFFIXES:
            failures.append(f"{name}: não é uma imagem PNG/JPG/WEBP/HEIC")
            continue

        config.ensure_dirs()
        stored_name = f"{uuid.uuid4().hex}{suffix}"
        stored_path = config.UPLOAD_DIR / stored_name
        stored_path.write_bytes(payload)

        try:
            result = ocr.run_ocr(stored_path, engine=engine or None)
        except Exception as exc:  # noqa: BLE001 - reported per file
            stored_path.unlink(missing_ok=True)
            failures.append(f"{name}: {exc}")
            continue

        reference_date = (reference or parsing.image_taken_on(stored_path)
                          or date.today())
        parsed = parsing.parse_screenshot(
            result.boxes, reference_date=reference_date, enabled_templates=enabled)

        statement_total_cents = None
        statement_month = None
        # The bill carousel only appears on the last screenshot of a set.
        if "itau" in enabled and index == len(items) - 1:
            lines = parsing.group_boxes_into_lines(result.boxes)
            statement_month = statement.current_statement(
                reference_date, bank="Itaú")
            statement_total_cents = itau_parser.extract_statement_total(
                lines, statement_month)

        for tx in parsed:
            tx.source_image = name
        pending.append({
            "filename": stored_name,
            "original_name": name,
            "result": result,
            "parsed": parsed,
            "statement_bank": "Itaú" if statement_total_cents is not None else None,
            "statement_month": statement_month if statement_total_cents is not None else None,
            "statement_total_cents": statement_total_cents,
        })

    if not pending:
        return {"batch_id": None, "failures": failures, "rows": 0, "imports": 0,
                "card": None}

    # The chosen card wins. Without one, trust a layout that belongs to a single
    # bank (Itaú, C6, Inter); otherwise leave it blank for review to ask.
    chosen_card = card if card in db.card_banks() else None
    if chosen_card is None:
        parsed_rows = [tx for item in pending for tx in item["parsed"]]
        chosen_card = _detected_bank(parsed_rows)
    if chosen_card:
        for item in pending:
            for tx in item["parsed"]:
                tx.bank = chosen_card

    # Resolve uncertain dates using the same purchase in a neighbouring screen.
    parsing.reconcile_screenshot_dates([item["parsed"] for item in pending])
    total_rows = 0
    for item in pending:
        result = item["result"]
        parsed = item["parsed"]
        total_rows += len(parsed)
        db.create_import(
            filename=item["filename"],
            original_name=item["original_name"],
            engine=result.engine,
            raw_text=result.as_text(),
            parsed_json=json.dumps([tx.to_dict() for tx in parsed],
                                   ensure_ascii=False),
            batch_id=batch_id,
            boxes_json=result.as_json(),
            statement_bank=item["statement_bank"],
            statement_month=item["statement_month"],
            statement_total_cents=item["statement_total_cents"],
            card_bank=chosen_card,
        )
    # Re-annotate the whole pending batch so a screenshot arriving later in the
    # day is checked against earlier pending screenshots, not only the DB.
    refresh_batch_duplicates(batch_id)
    return {"batch_id": batch_id, "failures": failures, "rows": total_rows,
            "imports": len(pending), "card": chosen_card}


def refresh_batch_duplicates(batch_id: str) -> None:
    """Recompute duplicate flags for every pending import in a batch in order.

    The index starts from saved transactions and accumulates rows from earlier
    pending images, so repeated rows in a later same-day screenshot are locked.
    """
    records = [record for record in db.get_batch(batch_id)
               if record["status"] == "pending"]
    if not records:
        return
    index = db.duplicate_index()
    batch_card = db.batch_card(batch_id) or "Inter"
    for record in records:
        rows = json.loads(record["parsed_json"] or "[]")
        default_bank = record["card_bank"] or batch_card
        normalized = [(row.get("occurred_on") or "", row.get("merchant") or "",
                       int(row.get("amount_cents") or 0),
                       row.get("date_source") or "",
                       row.get("bank") or default_bank)
                      for row in rows]
        matches = index.cover(normalized, where="batch")
        for row, match in zip(rows, matches):
            row["duplicate"] = match is not None
            row["duplicate_kind"] = match.kind if match else ""
            row["duplicate_note"] = match.describe() if match else ""
            row["duplicate_transaction_id"] = match.transaction_id if match else None
        db.update_import_parsed_json(
            record["id"], json.dumps(rows, ensure_ascii=False))


def batch_rows(batch_id: str) -> list[dict]:
    """Every parsed row in a batch, with its import id attached."""
    rows: list[dict] = []
    for record in db.get_batch(batch_id):
        for row in json.loads(record["parsed_json"] or "[]"):
            row["import_id"] = record["id"]
            row["source_image"] = row.get("source_image") or record["original_name"]
            rows.append(row)
    return rows


def batch_bill(batch_id: str) -> dict | None:
    """The captured statement total, when the screenshot carried one."""
    for record in db.get_batch(batch_id):
        if record["statement_total_cents"] is not None:
            return {
                "bank": record["statement_bank"],
                "month": record["statement_month"],
                "total_cents": int(record["statement_total_cents"]),
            }
    return None


def batch_status(batch_id: str) -> str:
    records = db.get_batch(batch_id)
    statuses = {record["status"] for record in records}
    if not statuses:
        return "missing"
    if "pending" in statuses:
        return "pending"
    return "saved" if "saved" in statuses else "discarded"


def _name_key(text: str) -> str:
    import unicodedata

    folded = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode()
    return " ".join(folded.casefold().split())


def ensure_installment_plan(merchant: str, amount_cents: int, number: int | None,
                            total: int | None, bank: str,
                            occurred_on: str) -> int | None:
    """Find or create the installment plan behind a "Parcela X de Y" row.

    The row's amount is that installment. `number` is which installment falls on
    the statement containing `occurred_on`, so the plan's first month is shifted
    back accordingly. Returns the plan id, or None when no plan applies.
    """
    if (amount_cents <= 0 or not number or not total or total < 2
            or number < 1 or number > total or total > 120):
        return None
    if bank not in db.card_banks():
        return None
    try:
        statement_month = statement.statement_for_date(occurred_on, bank=bank)
    except (TypeError, ValueError):
        return None
    first_month = db.shift_month(statement_month, -(number - 1))
    key = _name_key(merchant)
    for row in db.list_installments():
        if (row["bank"].casefold() == bank.casefold()
                and int(row["monthly_cents"]) == int(amount_cents)
                and int(row["total_installments"] or 1) == int(total)
                and row["first_month"] == first_month
                and _name_key(row["description"]) == key):
            return int(row["id"])
    return db.create_installment(
        description=merchant, monthly_cents=int(amount_cents),
        total=int(total), first_month=first_month, bank=bank)


def save_batch(batch_id: str) -> dict:
    """Save every parsed row, blocking duplicates. Returns a small report."""
    records = db.get_batch(batch_id)
    if not records:
        return {"error": "missing", "saved": 0, "duplicates": 0}
    card = db.batch_card(batch_id)
    if not card:
        return {"error": "no_card", "saved": 0, "duplicates": 0,
                "likely": 0, "incomplete": 0, "bill": None}
    if "pending" not in {record["status"] for record in records}:
        return {"saved": 0, "duplicates": 0, "already": True,
                "bill": batch_bill(batch_id)}

    index = db.duplicate_index()
    prepared: list[dict] = []
    skipped_duplicate = 0
    skipped_likely = 0
    skipped_incomplete = 0

    for record in records:
        for row in json.loads(record["parsed_json"] or "[]"):
            merchant = (row.get("merchant") or "").strip()
            amount_cents = int(row.get("amount_cents") or 0)
            occurred_on = row.get("occurred_on")
            if not merchant or not amount_cents or not occurred_on:
                skipped_incomplete += 1
                continue
            bank = (row.get("bank") or card).strip()
            if bank not in db.card_banks():
                bank = card
            matched = db.match_subscription(merchant, bank, amount_cents)
            prepared.append({
                "occurred_on": occurred_on,
                "occurred_time": row.get("occurred_time"),
                "merchant": merchant,
                "amount_cents": amount_cents,
                "currency": row.get("currency") or config.CURRENCY,
                "category": row.get("category") or categorize_mod.OTHER,
                "bank": bank,
                "is_subscription": bool(matched),
                "subscription_id": int(matched["id"]) if matched else None,
                "notes": None,
                "import_id": record["id"],
                "raw_line": row.get("raw_line"),
                "date_source": "confirmed",
                "installment_id": None,
                "installment_number": row.get("installment_number"),
                "installment_total": row.get("installment_total"),
            })

    groups: dict[int, list[dict]] = {}
    order: list[int] = []
    for row in prepared:
        key = int(row["import_id"])
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(row)

    rows: list[dict] = []
    for key in order:
        group = groups[key]
        matches = index.cover(
            [(r["occurred_on"], r["merchant"], r["amount_cents"], "confirmed",
              r["bank"]) for r in group])
        for row, match in zip(group, matches):
            if match is not None and match.kind == dedupe.EXACT:
                skipped_duplicate += 1
                continue
            # "Likely" means same date and amount with an OCR-variant name (a
            # truncated merchant, for example). The bot has no per-row override,
            # so it skips those too instead of silently adding a duplicate.
            if match is not None and match.kind == dedupe.LIKELY:
                skipped_likely += 1
                continue
            row.pop("date_source", None)
            number = row.pop("installment_number", None)
            total = row.pop("installment_total", None)
            if number and total and row["amount_cents"] > 0 and not row["is_subscription"]:
                row["installment_id"] = ensure_installment_plan(
                    row["merchant"], row["amount_cents"], number, total,
                    row["bank"], row["occurred_on"])
            rows.append(row)

    saved = db.insert_transactions(rows)
    has_bill = any(record["statement_total_cents"] is not None
                   for record in records)
    db.set_batch_status(batch_id, "saved" if saved or has_bill else "discarded")
    return {"saved": saved, "duplicates": skipped_duplicate,
            "likely": skipped_likely, "incomplete": skipped_incomplete,
            "bill": batch_bill(batch_id)}


def discard_batch(batch_id: str) -> bool:
    records = db.get_batch(batch_id)
    if not records:
        return False
    db.set_batch_status(batch_id, "discarded")
    return True
