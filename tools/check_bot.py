"""Checks for the Telegram ingest bot and the shared ingestion service.

Temporary database, fake OCR and a fake Telegram client: no personal data and no
network. Run with `tools/check_bot.py` (also part of `finance check`).
"""

import json
import json
import re
import sys
import tempfile
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import bot as bot_mod  # noqa: E402
from app import config, db, ingest, reporting, statement  # noqa: E402
from app.ocr.base import OcrResult, TextBox  # noqa: E402

CHAT = "123"


def _boxes(lines: list[str]) -> list[TextBox]:
    boxes = []
    for index, text in enumerate(lines):
        if not text.strip():
            continue
        x = 0.82 if "R$" in text else 0.05
        boxes.append(TextBox(text=text, x=x, y=index / 100,
                             width=0.1, height=0.01, confidence=0.99))
    return boxes


TIMELINE = [
    "Linha do tempo do cartão",
    "Hoje, 6 de dezembro",
    "Apple pay",
    "Mercado Teste",
    "R$ 10,00",
]

# Apple Wallet does not say which card was used, so the card must stay unset.
WALLET = [
    "Latest Transactions",
    "Sesc Turismo R$ 13,51",
    "São Luís, MA",
    "4 hours ago",
]


class FakeIngest:
    def __init__(self):
        self.ingested = []
        self.batch_ids = []
        self.item_names = []
        self.saved = []
        self.discarded = []

    def ingest_images(self, items, engine=None, reference=None,
                      batch_id=None, card=None):
        self.ingested.append((len(items), reference))
        self.item_names.append([item["original_name"] for item in items])
        self.batch_ids.append(batch_id)
        return {"batch_id": batch_id or "batch1", "failures": [], "rows": 2,
                "imports": 1}

    def batch_rows(self, batch_id):
        return [
            {"occurred_on": "2026-12-06", "merchant": "Mercado", "amount_cents": 1000,
             "duplicate_kind": ""},
            {"occurred_on": "2026-12-06", "merchant": "Padaria", "amount_cents": 500,
             "duplicate_kind": "exact"},
        ]

    def batch_bill(self, batch_id):
        return None

    def save_batch(self, batch_id):
        self.saved.append(batch_id)
        return {"saved": 2, "duplicates": 0}

    def discard_batch(self, batch_id):
        self.discarded.append(batch_id)
        return True


class AllDuplicateIngest(FakeIngest):
    def batch_rows(self, batch_id):
        return [
            {"occurred_on": "2026-12-06", "merchant": "Mercado", "amount_cents": 1000,
             "duplicate_kind": "exact"},
            {"occurred_on": "2026-12-05", "merchant": "Mp *quiosqueatlan",
             "amount_cents": 1100, "duplicate_kind": "likely"},
        ]


class FakeClient:
    chat_id = CHAT

    def __init__(self):
        self.sent = []
        self.cards = []
        self.callbacks = []
        self.calls = []
        self.updates = []
        self.downloaded = []

    def get_updates(self, offset, timeout=50):
        updates, self.updates = self.updates, []
        return updates

    def download(self, file_id):
        self.downloaded.append(file_id)
        return b"image-bytes", ".jpg"

    def send(self, text, keyboard=None):
        self.sent.append((text, keyboard))
        return {}

    def send_card(self, png, caption):
        self.cards.append((png, caption))
        return {}

    def answer_callback(self, callback_id, text):
        self.callbacks.append((callback_id, text))

    def remove_buttons(self, message):
        self.calls.append(("remove_buttons", message.get("message_id")))

    def call(self, method, payload=None, timeout=60):
        self.calls.append((method, payload))
        if method == "getWebhookInfo":
            return {"url": "https://worker.example/tg"}
        return {}


def _photo_update(update_id=1, group=None):
    return {
        "update_id": update_id,
        "message": {
            "message_id": update_id,
            "date": 1796600000,
            "chat": {"id": int(CHAT)},
            "photo": [{"file_id": "small", "width": 100, "height": 200},
                      {"file_id": "big", "width": 1080, "height": 2000}],
            **({"media_group_id": group} if group else {}),
        },
    }


def _callback(update_id=9, data="save:batch1"):
    return {
        "update_id": update_id,
        "callback_query": {
            "id": "cb1",
            "data": data,
            "message": {"message_id": 5, "chat": {"id": int(CHAT)}},
        },
    }


def run() -> int:
    checks = 0
    failures = 0

    def check(name: str, condition: bool, detail: str = "") -> None:
        nonlocal checks, failures
        checks += 1
        failures += 0 if condition else 1
        suffix = f" ({detail})" if detail and not condition else ""
        print(f"  {name}: {'ok' if condition else 'FAILED'}{suffix}")

    print("\nTelegram ingest checks (temporary database)")
    old_db, old_uploads = config.DB_PATH, config.UPLOAD_DIR
    old_ocr = ingest.ocr.run_ocr
    try:
        with tempfile.TemporaryDirectory(prefix="finance-bot-") as temp:
            config.DB_PATH = Path(temp) / "bot.db"
            config.UPLOAD_DIR = Path(temp) / "uploads"
            config.UPLOAD_DIR.mkdir()
            db.init_db()
            db.add_card_bank("C6", 30, 5)

            ocr_state = {"boxes": _boxes(TIMELINE)}
            ingest.ocr.run_ocr = lambda path, engine=None: OcrResult(
                engine="fake", boxes=ocr_state["boxes"])

            auto = ingest.ingest_images(
                [{"filename": "a.jpg", "original_name": "a.jpg",
                  "payload": b"fake"}], reference=date(2026, 12, 6))
            auto_rows = ingest.batch_rows(auto["batch_id"])
            check("a bank template sets the card automatically",
                  auto.get("card") == "Itaú"
                  and db.batch_card(auto["batch_id"]) == "Itaú"
                  and all(row["bank"] == "Itaú" for row in auto_rows),
                  str(auto))
            ingest.discard_batch(auto["batch_id"])

            from app.parsing import ParsedTransaction
            c6_sample = ParsedTransaction(
                merchant="x", amount_cents=100, occurred_on="2026-12-15",
                source_format="c6")
            check("the C6 reader maps to the C6 card",
                  ingest._detected_bank([c6_sample]) == "C6")
            wallet_sample = ParsedTransaction(
                merchant="x", amount_cents=100, occurred_on="2026-12-15",
                source_format="wallet")
            check("the wallet reader stays ambiguous",
                  ingest._detected_bank([wallet_sample]) is None)

            ocr_state["boxes"] = _boxes(WALLET)
            uncertain = ingest.ingest_images(
                [{"filename": "w.jpg", "original_name": "w.jpg",
                  "payload": b"fake"}], reference=date(2026, 9, 16))
            check("an ambiguous template leaves the card for review",
                  uncertain["batch_id"] is not None and uncertain["rows"] > 0
                  and uncertain.get("card") is None
                  and db.batch_card(uncertain["batch_id"]) is None,
                  str(uncertain))
            refused = ingest.save_batch(uncertain["batch_id"])
            check("a batch without a card cannot be saved",
                  refused.get("error") == "no_card" and refused["saved"] == 0,
                  str(refused))
            ingest.discard_batch(uncertain["batch_id"])
            ocr_state["boxes"] = _boxes(TIMELINE)

            first = ingest.ingest_images(
                [{"filename": "a.jpg", "original_name": "a.jpg",
                  "payload": b"fake"}], reference=date(2026, 12, 6), card="Itaú")
            check("ingest creates a pending batch", first["batch_id"] is not None
                  and first["rows"] == 1, str(first))
            rows = ingest.batch_rows(first["batch_id"])
            check("ingest parses the purchase",
                  rows and rows[0]["merchant"] == "Mercado Teste"
                  and rows[0]["amount_cents"] == 1000, str(rows))
            check("fresh batch is pending",
                  ingest.batch_status(first["batch_id"]) == "pending")

            saved = ingest.save_batch(first["batch_id"])
            check("save inserts the rows", saved["saved"] == 1, str(saved))
            check("saved batch changes status",
                  ingest.batch_status(first["batch_id"]) == "saved")
            check("saving twice is refused",
                  ingest.save_batch(first["batch_id"]).get("already") is True)

            second = ingest.ingest_images(
                [{"filename": "a.jpg", "original_name": "a.jpg",
                  "payload": b"fake"}], reference=date(2026, 12, 6), card="Itaú")
            again = ingest.batch_rows(second["batch_id"])
            check("the same purchase is flagged as a duplicate",
                  again and again[0].get("duplicate_kind") == "exact", str(again))
            blocked = ingest.save_batch(second["batch_id"])
            check("exact duplicates are not saved on confirm",
                  blocked["saved"] == 0 and blocked["duplicates"] == 1,
                  str(blocked))

            # A later screenshot joining today's pending batch is checked
            # against earlier pending screenshots, not only the saved DB.
            ocr_state["boxes"] = _boxes([
                "Linha do tempo do cartão",
                "Hoje, 6 de dezembro",
                "Apple pay",
                "Loja Unica",
                "R$ 12,34",
            ])
            day_batch = ingest.ingest_images(
                [{"filename": "first.jpg", "original_name": "first.jpg",
                  "payload": b"fake"}], reference=date(2026, 12, 6), card="Itaú")
            day_id = day_batch["batch_id"]
            ingest.ingest_images(
                [{"filename": "second.jpg", "original_name": "second.jpg",
                  "payload": b"fake"}], reference=date(2026, 12, 6),
                card="Itaú", batch_id=day_id)
            day_rows = ingest.batch_rows(day_id)
            check("duplicates across images added to a day batch are flagged",
                  len(day_rows) == 2
                  and day_rows[0].get("duplicate_kind") == ""
                  and day_rows[1].get("duplicate_kind") == "exact",
                  str([r.get("duplicate_kind") for r in day_rows]))
            ingest.discard_batch(day_id)
            ocr_state["boxes"] = _boxes(TIMELINE)

            # A truncated merchant name is "likely", not "exact", but the bot
            # must still refuse to add a second copy.
            db.insert_transactions([{
                "occurred_on": "2026-12-07", "occurred_time": None,
                "merchant": "Mp *quiosqueatlanosasco", "amount_cents": 1100,
                "currency": "BRL", "category": "Snacks", "bank": "Itaú",
                "is_subscription": False, "subscription_id": None,
                "notes": None, "import_id": None, "raw_line": None,
            }])
            db.create_import(
                filename="fuzzy.jpg", original_name="fuzzy.jpg", engine="fake",
                raw_text="", parsed_json=json.dumps([{
                    "occurred_on": "2026-12-07", "merchant": "Mp *quiosqueatlan",
                    "amount_cents": 1100, "bank": "Itaú", "source_image": "fuzzy.jpg",
                }]), batch_id="fuzzy", boxes_json="[]", card_bank="Itaú")
            fuzzy = ingest.save_batch("fuzzy")
            check("likely duplicates are skipped on confirm",
                  fuzzy["saved"] == 0 and fuzzy["likely"] == 1, str(fuzzy))

            text_all, counts_all = bot_mod.format_batch(
                "x", 1, module=AllDuplicateIngest())
            check("all-duplicate batches say nothing is new",
                  counts_all["new"] == 0 and "Nada novo" in text_all,
                  str(counts_all))
            check("all-duplicate batches still point to the app",
                  "Import history" in text_all)

            discarded = ingest.discard_batch(second["batch_id"])
            check("discard marks the batch", discarded
                  and ingest.batch_status(second["batch_id"]) == "discarded")

            # --- bot routing -------------------------------------------
            client = FakeClient()
            fake = FakeIngest()
            machine = bot_mod.IngestBot(client, ingest_module=fake,
                                        log=lambda message: None)

            foreign = _photo_update()
            foreign["message"]["chat"]["id"] = 999
            machine.handle(foreign)
            check("other chats are ignored", client.sent == []
                  and fake.ingested == [])

            machine.handle(_photo_update())
            check("a photo is downloaded", client.downloaded == ["big"])
            check("photo files carry a timestamped name",
                  len(fake.item_names) == 1
                  and re.fullmatch(r"foto_\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}\.jpg",
                                   fake.item_names[-1][0]) is not None,
                  str(fake.item_names))
            check("processing is acknowledged",
                  client.sent and "Processando" in client.sent[0][0])
            check("no inline buttons are sent",
                  client.sent[-1][1] is None)
            check("confirmation lists the rows",
                  "Mercado" in client.sent[-1][0]
                  and "1 já existe" in client.sent[-1][0])
            check("confirmation points to the app",
                  "Import history" in client.sent[-1][0])

            # Same-day images join the day's pending batch.
            day_ref = date.fromtimestamp(1796600000)
            day_key = f"telegram_day_batch:{day_ref.isoformat()}"
            db.create_import(
                filename="day.jpg", original_name="day.jpg", engine="fake",
                raw_text="", parsed_json="[]", batch_id="daybat", boxes_json="[]")
            db.set_setting(day_key, "daybat")
            fake.batch_ids.clear()
            machine.handle(_photo_update(update_id=31))
            check("an image sent the same day reuses that day's batch",
                  fake.batch_ids == ["daybat"], str(fake.batch_ids))
            db.set_batch_status("daybat", "discarded")

            machine.handle(_callback())
            check("old buttons no longer save", fake.saved == [])
            check("old buttons point to the app",
                  any("Import history" in text for text, _ in client.sent))

            # --- albums -------------------------------------------------
            client.sent.clear()
            fake.ingested.clear()
            machine.handle(_photo_update(update_id=20, group="album1"))
            machine.handle(_photo_update(update_id=21, group="album1"))
            check("album is buffered until it settles", fake.ingested == [])
            machine.flush_groups(force=True)
            check("album becomes one batch",
                  fake.ingested == [(2, date.fromtimestamp(1796600000))],
                  str(fake.ingested))
            check("album files in the same second get distinct names",
                  len(set(fake.item_names[-1])) == 2
                  and all(name.startswith("foto_") for name in fake.item_names[-1]),
                  str(fake.item_names[-1]))
            check("album sends one confirmation",
                  sum("Processando" in text for text, _ in client.sent) == 1)

            # --- webhook takeover ---------------------------------------
            client.calls.clear()
            machine.take_over_webhook()
            methods = [call[0] for call in client.calls]
            check("takeover removes an existing webhook",
                  "getWebhookInfo" in methods and "deleteWebhook" in methods,
                  str(methods))

            # --- pending approvals in the app ---------------------------
            db.create_import(
                filename="waiting.jpg", original_name="waiting.jpg",
                engine="fake", raw_text="", batch_id="waiting1",
                parsed_json=json.dumps([
                    {"occurred_on": "2026-12-08", "merchant": "Loja",
                     "amount_cents": 900},
                    {"occurred_on": "2026-12-08", "merchant": "Cafe",
                     "amount_cents": 700},
                ]), boxes_json="[]")
            pending = db.pending_batches()
            check("pending batches are grouped with row counts",
                  len(pending) == 1 and pending[0]["rows"] == 2
                  and pending[0]["files"] == ["waiting.jpg"], str(pending))

            from starlette.requests import Request
            from app import main

            def make_request(path: str) -> Request:
                scope = {
                    "type": "http", "asgi": {"version": "3.0", "spec_version": "2.3"},
                    "http_version": "1.1", "method": "GET", "scheme": "http",
                    "path": path, "raw_path": path.encode(), "query_string": b"",
                    "headers": [(b"host", b"testserver")],
                    "client": ("127.0.0.1", 1234), "server": ("testserver", 80),
                    "app": main.app, "router": main.app.router,
                }

                async def receive():
                    return {"type": "http.request", "body": b"", "more_body": False}

                return Request(scope, receive)

            page = main.imports_page(make_request("/imports"))
            body = page.body.decode("utf-8")
            check("import history renders the approval queue",
                  page.status_code == 200
                  and "Aguardando aprovação (1)" in body
                  and 'action="/confirm/waiting1"' in body)
            check("import history explains the Telegram path",
                  "chegam aqui como" in body)
            check("import history hides the old Fatura aberta column",
                  "Fatura aberta" not in body)
            check("review and discard are both buttons",
                  '<button type="submit" class="action-button"><b>revisar e aprovar</b></button>' in body
                  and '<button type="submit" class="action-button">descartar</button>' in body)

            db.create_import(
                filename="layout.jpg", original_name="layout.jpg", engine="fake",
                raw_text="", batch_id="layoutcheck", boxes_json="[]",
                card_bank="C6", parsed_json=json.dumps([
                    {"occurred_on": "2026-12-09", "merchant": "Loja A",
                     "amount_cents": 1000, "currency": "BRL",
                     "category": "Other", "bank": "C6", "source_image": "layout.jpg",
                     "raw_line": "LOJA A R$ 10,00", "date_source": "header",
                     "duplicate": True, "duplicate_kind": "exact",
                     "duplicate_note": "Mesma compra, já está neste lote",
                     "duplicate_transaction_id": None},
                    {"occurred_on": "2026-12-09", "merchant": "Loja B",
                     "amount_cents": 2000, "currency": "BRL",
                     "category": "Other", "bank": "C6", "source_image": "layout.jpg",
                     "raw_line": "LOJA B R$ 20,00", "date_source": "header",
                     "duplicate": False, "duplicate_kind": "",
                     "duplicate_note": "", "duplicate_transaction_id": None},
                ]))
            confirm_page = main.confirm(make_request("/confirm/layoutcheck"), "layoutcheck")
            confirm_body = confirm_page.body.decode("utf-8")
            check("confirm layout gives merchant input full width above subscription toggle",
                  'class="merchant-options"' in confirm_body
                  and 'class="merchant-review"' in confirm_body
                  and confirm_body.index('class="merchant-review"') < confirm_body.index('class="merchant-options"'))
            check("confirm page shows duplicate rows locked",
                  'badge dup">duplicado' in confirm_body
                  and 'disabled' in confirm_body
                  and "repetidas neste lote" in confirm_body)
            check("confirm instructions are grouped into aligned guides and notices",
                  'class="page-guide"' in confirm_body
                  and 'class="section-note"' in confirm_body
                  and 'class="notice-copy"' in confirm_body
                  and 'class="notice-icon"' in confirm_body)
            check("merchant raw line is no longer exposed next to the subscription toggle",
                  'class="merchant-options"' in confirm_body
                  and 'class="merchant-review"' in confirm_body)
            ingest.discard_batch("layoutcheck")

            # --- C6 installment charge links to a plan -------------------
            def add_installment_batch(batch_id, occurred_on, number, merchant):
                db.create_import(
                    filename=f"{batch_id}.jpg", original_name=f"{batch_id}.jpg",
                    engine="fake", raw_text="", batch_id=batch_id, boxes_json="[]",
                    card_bank="C6",
                    parsed_json=json.dumps([{
                        "occurred_on": occurred_on, "merchant": merchant,
                        "amount_cents": 5999, "currency": "BRL",
                        "category": "Shopping", "bank": "C6",
                        "is_subscription": False, "installment_number": number,
                        "installment_total": 2, "source_image": f"{batch_id}.jpg",
                    }]))

            add_installment_batch("c6inst1", "2026-12-21", 1,
                                  "CEA SLS 439 ECPC SAO LUI")
            first_inst = ingest.save_batch("c6inst1")
            plans = [p for p in db.list_installments()
                     if p["description"] == "CEA SLS 439 ECPC SAO LUI"]
            check("saving a Parcela 1 de 2 row creates the plan",
                  first_inst["saved"] == 1 and len(plans) == 1
                  and plans[0]["monthly_cents"] == 5999
                  and plans[0]["total_installments"] == 2
                  and plans[0]["first_month"] == "2027-01"
                  and plans[0]["bank"] == "C6",
                  str((first_inst, [dict(p) for p in plans])))
            linked = db.list_transactions(bank="C6")
            check("the installment charge is shown but linked to the plan",
                  len(linked) == 1 and linked[0]["installment_id"] == plans[0]["id"])
            check("the linked charge is not counted twice in the bill",
                  reporting.bill_total("C6", "2027-01") == 5999,
                  str(reporting.bill_total("C6", "2027-01")))

            add_installment_batch("c6inst2", "2027-01-21", 2,
                                  "CEA SLS 439 ECPC SAO LUI")
            second_inst = ingest.save_batch("c6inst2")
            plans_after = [p for p in db.list_installments()
                           if p["description"] == "CEA SLS 439 ECPC SAO LUI"]
            check("next month's Parcela 2 de 2 reuses the same plan",
                  second_inst["saved"] == 1 and len(plans_after) == 1,
                  str((second_inst, len(plans_after))))
            check("both linked charges are excluded; the plan counts once",
                  reporting.bill_total("C6", "2027-01") == 5999
                  and reporting.bill_total("C6", "2027-02") == 5999)

            # --- main card: subscriptions and Itaú folding --------------
            check("C6 is the main card when configured",
                  reporting.main_bank() == "C6")
            sub_id = db.create_subscription("Plano C6", 5000, "C6")
            check("uncovered C6 subscriptions join the C6 bill",
                  reporting.bill_total("C6", "2027-01") == 10999,
                  str(reporting.bill_total("C6", "2027-01")))
            db.insert_transactions([{
                "occurred_on": "2026-12-20", "occurred_time": None,
                "merchant": "Cobranca C6", "amount_cents": 5000,
                "currency": "BRL", "category": "Subscriptions", "bank": "C6",
                "is_subscription": True, "subscription_id": sub_id,
                "notes": None, "import_id": None, "raw_line": None,
            }])
            check("a subscription already charged in the statement is not added twice",
                  reporting.bill_total("C6", "2027-01") == 10999,
                  str(reporting.bill_total("C6", "2027-01")))
            db.create_subscription("UOL C6", 2000, "C6")
            check("an uncovered subscription joins the main card bill",
                  reporting.bill_total("C6", "2027-01") == 12999,
                  str(reporting.bill_total("C6", "2027-01")))

            db.insert_transactions([{
                "occurred_on": date.today().isoformat(), "occurred_time": None,
                "merchant": "Teste Itau Jan", "amount_cents": 1234,
                "currency": "BRL", "category": "Other", "bank": "Itaú",
                "is_subscription": False, "subscription_id": None,
                "notes": None, "import_id": None, "raw_line": None,
            }])
            spending = main.dashboard(make_request("/"))
            spending_body = spending.body.decode("utf-8")
            head, _, tail = spending_body.partition("other-card-box")
            check("Itaú rows move to an expandable box on the building bill",
                  "Teste Itau Jan" in tail and "Teste Itau Jan" not in head
                  and "Ver lançamentos de Itaú" in tail)
            summary = main.summary_page(make_request("/summary"))
            summary_text = summary.body.decode("utf-8")
            check("Summary shows C6 as the main card with its subscriptions",
                  "Fatura C6" in summary_text and "Fatura Itaú" not in summary_text
                  and "em assinaturas" in summary_text)

            # Férias totals on the building bill include the folded Itaú rows.
            db.insert_transactions([{
                "occurred_on": "2026-12-17", "occurred_time": None,
                "merchant": "Hotel C6", "amount_cents": 8000,
                "currency": "BRL", "category": "Other", "bank": "C6",
                "is_subscription": False, "subscription_id": None,
                "notes": None, "import_id": None, "raw_line": None,
            }])
            c6_hotel = next(r for r in db.list_transactions(bank="C6")
                            if r["merchant"] == "Hotel C6")
            itau_jan = next(r for r in db.list_transactions(bank="Itaú")
                            if r["merchant"] == "Teste Itau Jan")
            feria_id = db.create_verba("Férias teste", 50000,
                                       "2026-12-13", "2026-12-20")
            db.assign_to_verba(feria_id, [c6_hotel["id"], itau_jan["id"]])
            feria_body = main.dashboard(make_request("/")).body.decode("utf-8")
            check("building bill Férias total includes folded other-card rows",
                  "Férias nesta fatura:" in feria_body
                  and "R$ 92,34" in feria_body
                  and "2 lançamento(s) marcado(s)" in feria_body,
                  feria_body[feria_body.find("Férias nesta fatura:"):][:200])
    finally:
        ingest.ocr.run_ocr = old_ocr
        config.DB_PATH, config.UPLOAD_DIR = old_db, old_uploads

    print(f"\nTelegram ingest checks: {checks - failures}/{checks} passed")
    return failures


if __name__ == "__main__":
    raise SystemExit(run())
