"""Checks for banks, closing and due days, bill reminders and card choices.

Runs against a temporary database; never opens the personal one. Run with
`tools/check_banks.py` (also part of `finance check`).
"""

import sys
import tempfile
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import config, db, ingest, reporting, statement  # noqa: E402
from app.ocr.base import OcrResult, TextBox  # noqa: E402


def _tx(bank: str, occurred_on: str, merchant: str, amount_cents: int) -> dict:
    return {"occurred_on": occurred_on, "occurred_time": None, "merchant": merchant,
            "amount_cents": amount_cents, "currency": "BRL", "category": "Other",
            "bank": bank, "is_subscription": False, "subscription_id": None,
            "notes": None, "import_id": None, "raw_line": None}


def run() -> int:
    checks = 0
    failures = 0

    def check(name: str, condition: bool, detail: str = "") -> None:
        nonlocal checks, failures
        checks += 1
        failures += 0 if condition else 1
        suffix = f" ({detail})" if detail and not condition else ""
        print(f"  {name}: {'ok' if condition else 'FAILED'}{suffix}")

    print("\nBank and bill checks (temporary database)")
    old_db = config.DB_PATH
    old_uploads = config.UPLOAD_DIR
    old_ocr = ingest.ocr.run_ocr
    try:
        with tempfile.TemporaryDirectory(prefix="finance-banks-") as temp:
            config.DB_PATH = Path(temp) / "banks.db"
            config.UPLOAD_DIR = Path(temp) / "uploads"
            config.UPLOAD_DIR.mkdir()
            db.init_db()

            # --- statement cycles keep the rules the app already had ------
            check("Itaú purchase on 6 Dec is on the December bill",
                  statement.statement_for_date("2026-12-06", bank="Itaú") == "2026-12")
            check("Itaú purchase on 7 Dec is on the January bill",
                  statement.statement_for_date("2026-12-07", bank="Itaú") == "2027-01")
            check("Itaú December bill period is 7 Nov to 6 Dec",
                  statement.statement_period("2026-12", bank="Itaú")
                  == ("2026-11-07", "2026-12-06"))
            check("Inter purchase on 22 Oct is on the November bill",
                  statement.statement_for_date("2026-10-22", bank="Inter") == "2026-11")
            check("Inter purchase on 23 Oct is on the December bill",
                  statement.statement_for_date("2026-10-23", bank="Inter") == "2026-12")
            check("Inter December bill period is 23 Oct to 22 Nov",
                  statement.statement_period("2026-12", bank="Inter")
                  == ("2026-10-23", "2026-11-22"))
            check("Itaú bill is due on 15 Dec",
                  statement.due_date("2026-12", "Itaú") == date(2026, 12, 15))
            check("Inter bill for December is due on 1 Dec",
                  statement.due_date("2026-12", "Inter") == date(2026, 12, 1))

            # --- the banks the user gave -------------------------------
            db.add_card_bank("C6", 30, 5)
            db.add_card_bank("PicPay", 15, 20)
            db.add_card_bank("Mercado Pago", 12, 17)
            check("C6 purchase on 15 Dec goes to the January bill (due 5 Jan)",
                  statement.statement_for_date("2026-12-15", bank="C6") == "2027-01"
                  and statement.due_date("2027-01", "C6") == date(2027, 1, 5))
            check("C6 January bill covers 1 Dec to 30 Dec",
                  statement.statement_period("2027-01", bank="C6")
                  == ("2026-12-01", "2026-12-30"))
            check("PicPay purchase on 15 Dec goes to the December bill (due 20 Dec)",
                  statement.statement_for_date("2026-12-15", bank="PicPay") == "2026-12"
                  and statement.due_date("2026-12", "PicPay") == date(2026, 12, 20))
            check("Mercado Pago purchase on 15 Dec goes to the January bill (due 17 Jan)",
                  statement.statement_for_date("2026-12-15", bank="Mercado Pago") == "2027-01"
                  and statement.due_date("2027-01", "Mercado Pago") == date(2027, 1, 17))
            check("February has no 30th: C6 closes on the last day",
                  statement.statement_period("2027-02", bank="C6")[1] == "2027-01-30")

            # --- seeding the banks from the old settings ----------------
            with db.connect() as conn:
                conn.execute("DELETE FROM banks")
                conn.execute("INSERT INTO settings (key, value, updated_at)"
                             " VALUES ('card_banks', '[\"Inter\", \"Itaú\"]', 'x')")
                conn.execute("INSERT INTO settings (key, value, updated_at)"
                             " VALUES ('archived_banks', '[\"BB\"]', 'x')")
                conn.execute("INSERT INTO settings (key, value, updated_at)"
                             " VALUES ('statement_cutoff_day_itau', '6', 'x')")
                conn.execute("INSERT INTO installments (description, monthly_cents,"
                             " total_installments, first_month, bank, currency, created_at)"
                             " VALUES ('Plano', 1000, 2, '2026-12', 'BB', 'BRL', 'x')")
                conn.execute("INSERT INTO subscriptions (description, monthly_cents,"
                             " bank, currency, active, created_at)"
                             " VALUES ('Serviço', 500, 'PicPay', 'BRL', 1, 'x')")
                conn.execute("DELETE FROM settings WHERE key LIKE 'statement_cutoff%'")
                db._seed_banks(conn)
                rows = {row["name"]: dict(row) for row in conn.execute(
                    "SELECT * FROM banks")}
            check("seeding keeps the settings card list",
                  rows["Itaú"]["kind"] == "card" and rows["Itaú"]["active"] == 1)
            check("seeding applies the due days the user gave",
                  rows["Itaú"]["due_day"] == 15 and rows["Inter"]["due_day"] == 1
                  and rows["PicPay"]["due_day"] == 20 and rows["PicPay"]["closing_day"] == 15)
            check("seeding archives BB and keeps it as an account",
                  rows["BB"]["active"] == 0 and rows["BB"]["kind"] == "account")
            check("a bank found only on subscriptions is registered",
                  rows["PicPay"]["kind"] == "card")
            check("the archived bank is not offered for new expenses",
                  "BB" not in db.card_banks())

            # --- editing days -------------------------------------------
            check("a closing day of 40 is refused",
                  db.set_bank_days("C6", closing_day=40)[0] is False)
            check("saving days keeps the other value",
                  db.set_bank_days("Inter", closing_day=22)[0] is True
                  and db.bank_due_day("Inter") == 1)

            # --- bill reminders on a fixed day -------------------------
            today = date(2026, 12, 15)
            db.insert_transactions([
                _tx("Itaú", "2026-12-01", "Mercado", 10000),
                _tx("Itaú", "2026-12-02", "Padaria", 2000),
                _tx("Itaú", "2026-12-03", "Estorno", -3000),
            ])
            reminders = reporting.bill_reminders(today)
            check("only the next unpaid bill per card is listed",
                  len(reminders) == len({r["bank"] for r in reminders}), str(reminders))
            itau = [r for r in reminders if r["bank"] == "Itaú" and r["statement"] == "2026-12"]
            check("Itaú's December bill is due today and listed",
                  len(itau) == 1 and itau[0]["status"] == "today"
                  and itau[0]["total_cents"] == 9000, str(itau))
            check("the reminder lists the bill period",
                  itau and itau[0]["period"] == "2026-11-07 – 2026-12-06")
            check("banks with no bill to pay are not listed",
                  not [r for r in reminders if r["bank"] == "C6"])
            check("BB is never listed", not [r for r in reminders if r["bank"] == "BB"])

            db.mark_bill_paid("Itaú", "2026-12", reporting.bill_total("Itaú", "2026-12"))
            after = reporting.bill_reminders(today)
            check("a paid bill leaves the reminders",
                  not [r for r in after if r["bank"] == "Itaú" and r["statement"] == "2026-12"])
            db.unmark_bill_paid("Itaú", "2026-12")
            back = reporting.bill_reminders(today)
            check("unmarking returns the bill",
                  [r for r in back if r["bank"] == "Itaú" and r["statement"] == "2026-12"])

            overdue = reporting.bill_reminders(date(2026, 12, 20))
            check("a bill past its due day is overdue",
                  [r for r in overdue if r["bank"] == "Itaú"
                   and r["statement"] == "2026-12" and r["status"] == "overdue"])

            # --- renaming and archiving keep history --------------------
            db.mark_bill_paid("Itaú", "2026-12", 9000)
            ok, _ = db.rename_card_bank("Itaú", "Itau")
            check("renaming moves the bank record and its bill marks",
                  ok and db.bank_record("Itau") is not None
                  and db.bill_paid("Itau", "2026-12") is not None
                  and db.bank_record("Itaú") is None)
            db.rename_card_bank("Itau", "Itaú")
            db.add_card_bank("C6", 30, 5)
            ok, _ = db.delete_card_bank("C6")
            check("archiving keeps the bank's due day",
                  ok and db.bank_due_day("C6") == 5 and "C6" not in db.card_banks(),
                  f"ok={ok} due={db.bank_due_day('C6')} card={db.card_banks()}")
            db.add_card_bank("C6", 30, 5)
            check("restoring an archived bank keeps its days",
                  "C6" in db.card_banks() and db.bank_due_day("C6") == 5)

            # --- the card a batch is read for ---------------------------
            ingest.ocr.run_ocr = lambda path, engine=None: OcrResult(
                engine="fake", boxes=[
                    TextBox(text="Linha do tempo do cartão", x=0.05, y=0.01,
                            width=0.4, height=0.01, confidence=0.99),
                    TextBox(text="Hoje, 6 de dezembro", x=0.05, y=0.03,
                            width=0.4, height=0.01, confidence=0.99),
                    TextBox(text="Apple pay", x=0.05, y=0.05, width=0.2,
                            height=0.01, confidence=0.99),
                    TextBox(text="Mercado Teste", x=0.05, y=0.07, width=0.4,
                            height=0.01, confidence=0.99),
                    TextBox(text="R$ 10,00", x=0.82, y=0.07, width=0.1,
                            height=0.01, confidence=0.99),
                ])
            chosen = ingest.ingest_images(
                [{"filename": "c.jpg", "original_name": "c.jpg", "payload": b"x"}],
                reference=date(2026, 12, 6), card="C6")
            rows = ingest.batch_rows(chosen["batch_id"])
            check("the chosen card is recorded on the batch",
                  db.batch_card(chosen["batch_id"]) == "C6")
            check("every row takes the chosen card",
                  rows and all(row["bank"] == "C6" for row in rows), str(rows))
            db.set_batch_card(chosen["batch_id"], "PicPay")
            check("changing the batch card moves every row",
                  all(row["bank"] == "PicPay" for row in ingest.batch_rows(chosen["batch_id"])))
            saved = ingest.save_batch(chosen["batch_id"])
            check("the saved purchase lands on the chosen card",
                  saved.get("saved") == 1 and db.list_transactions(bank="PicPay"))

            # --- manual entry needs a card ------------------------------
            from starlette.requests import Request
            from app import main

            async def post_new(form: dict):
                from urllib.parse import urlencode
                body = urlencode(form).encode()
                scope = {"type": "http", "asgi": {"version": "3.0", "spec_version": "2.3"},
                         "http_version": "1.1", "method": "POST", "scheme": "http",
                         "path": "/transactions/new", "raw_path": b"/transactions/new",
                         "query_string": b"", "client": ("127.0.0.1", 1),
                         "server": ("testserver", 80), "app": main.app,
                         "router": main.app.router,
                         "headers": [(b"host", b"testserver"),
                                     (b"content-type", b"application/x-www-form-urlencoded"),
                                     (b"content-length", str(len(body)).encode())]}
                delivered = False

                async def receive():
                    nonlocal delivered
                    if not delivered:
                        delivered = True
                        return {"type": "http.request", "body": body, "more_body": False}
                    return {"type": "http.disconnect"}
                return await main.create_transaction(Request(scope, receive))

            import asyncio
            before = len(db.list_transactions())
            no_card = asyncio.run(post_new({"merchant": "Loja", "amount": "10,00",
                                            "date": "2026-12-10", "bank": ""}))
            check("a manual purchase without a card is refused",
                  "error=" in no_card.headers.get("location", "")
                  and len(db.list_transactions()) == before)
            with_card = asyncio.run(post_new({"merchant": "Loja", "amount": "10,00",
                                              "date": "2026-12-10", "bank": "C6"}))
            check("a manual purchase with a card is saved on it",
                  len(db.list_transactions()) == before + 1
                  and db.list_transactions(bank="C6"))

            # --- Settings and the approval page render ------------------
            from app import main as app_main  # noqa: F401 - already imported

            page = app_main.settings_page(_request("/settings", app_main))
            body = page.body.decode("utf-8")
            check("settings shows closing and due days per bank",
                  "Dia de fechamento" in body and "Dia de vencimento" in body
                  and "/settings/bank-days" in body)
    finally:
        config.DB_PATH = old_db
        config.UPLOAD_DIR = old_uploads
        ingest.ocr.run_ocr = old_ocr

    print(f"\nBank and bill checks: {checks - failures}/{checks} passed")
    return failures


def _request(path: str, app_main):
    from starlette.requests import Request
    scope = {"type": "http", "asgi": {"version": "3.0", "spec_version": "2.3"},
             "http_version": "1.1", "method": "GET", "scheme": "http",
             "path": path, "raw_path": path.encode(), "query_string": b"",
             "headers": [(b"host", b"testserver")], "client": ("127.0.0.1", 1),
             "server": ("testserver", 80), "app": app_main.app,
             "router": app_main.app.router}

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}
    return Request(scope, receive)


if __name__ == "__main__":
    raise SystemExit(run())
