"""Checks for the Telegram ingest bot and the shared ingestion service.

Temporary database, fake OCR and a fake Telegram client: no personal data and no
network. Run with `tools/check_bot.py` (also part of `finance check`).
"""

import json
import sys
import tempfile
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import bot as bot_mod  # noqa: E402
from app import config, db, ingest  # noqa: E402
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


class FakeIngest:
    def __init__(self):
        self.ingested = []
        self.saved = []
        self.discarded = []

    def ingest_images(self, items, engine=None, reference=None):
        self.ingested.append((len(items), reference))
        return {"batch_id": "batch1", "failures": [], "rows": 2, "imports": 1}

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

            ingest.ocr.run_ocr = lambda path, engine=None: OcrResult(
                engine="fake", boxes=_boxes(TIMELINE))

            first = ingest.ingest_images(
                [{"filename": "a.jpg", "original_name": "a.jpg",
                  "payload": b"fake"}], reference=date(2026, 12, 6))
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
                  "payload": b"fake"}], reference=date(2026, 12, 6))
            again = ingest.batch_rows(second["batch_id"])
            check("the same purchase is flagged as a duplicate",
                  again and again[0].get("duplicate_kind") == "exact", str(again))
            blocked = ingest.save_batch(second["batch_id"])
            check("exact duplicates are not saved on confirm",
                  blocked["saved"] == 0 and blocked["duplicates"] == 1,
                  str(blocked))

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
                }]), batch_id="fuzzy", boxes_json="[]")
            fuzzy = ingest.save_batch("fuzzy")
            check("likely duplicates are skipped on confirm",
                  fuzzy["saved"] == 0 and fuzzy["likely"] == 1, str(fuzzy))

            text_all, counts_all = bot_mod.format_batch(
                "x", 1, module=AllDuplicateIngest())
            check("all-duplicate batches say nothing is new",
                  counts_all["new"] == 0 and "Nada novo" in text_all,
                  str(counts_all))
            check("all-duplicate batches hide Salvar",
                  bot_mod.confirmation_keyboard("x", can_save=False)
                  == {"inline_keyboard": [[
                      {"text": "Descartar", "callback_data": "discard:x"}]]})

            discarded = ingest.discard_batch(second["batch_id"])
            check("discard marks the batch", discarded
                  and ingest.batch_status(second["batch_id"]) == "discarded")

            # --- bot routing -------------------------------------------
            client = FakeClient()
            fake = FakeIngest()
            published = []
            machine = bot_mod.IngestBot(client, ingest_module=fake,
                                        publisher=lambda: published.append(True),
                                        log=lambda message: None)

            foreign = _photo_update()
            foreign["message"]["chat"]["id"] = 999
            machine.handle(foreign)
            check("other chats are ignored", client.sent == []
                  and fake.ingested == [])

            machine.handle(_photo_update())
            check("a photo is downloaded", client.downloaded == ["big"])
            check("processing is acknowledged",
                  client.sent and "Processando" in client.sent[0][0])
            keyboard = client.sent[-1][1]
            check("confirmation carries save/discard buttons",
                  keyboard["inline_keyboard"][0][0]["callback_data"] == "save:batch1"
                  and keyboard["inline_keyboard"][0][1]["callback_data"] == "discard:batch1")
            check("confirmation lists the rows",
                  "Mercado" in client.sent[-1][0]
                  and "1 já existe" in client.sent[-1][0])

            machine.handle(_callback())
            check("save callback runs the save",
                  fake.saved == ["batch1"] and published == [True])
            check("save callback replies with counts",
                  any("Salvei 2" in text for text, _ in client.sent))

            client.sent.clear()
            machine.handle(_callback(update_id=10, data="discard:batch1"))
            check("discard callback runs the discard",
                  fake.discarded == ["batch1"]
                  and any("Descartado" in text for text, _ in client.sent))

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
            check("album sends one confirmation",
                  sum("Processando" in text for text, _ in client.sent) == 1)

            # --- webhook takeover ---------------------------------------
            client.calls.clear()
            machine.take_over_webhook()
            methods = [call[0] for call in client.calls]
            check("takeover removes an existing webhook",
                  "getWebhookInfo" in methods and "deleteWebhook" in methods,
                  str(methods))
    finally:
        ingest.ocr.run_ocr = old_ocr
        config.DB_PATH, config.UPLOAD_DIR = old_db, old_uploads

    print(f"\nTelegram ingest checks: {checks - failures}/{checks} passed")
    return failures


if __name__ == "__main__":
    raise SystemExit(run())
