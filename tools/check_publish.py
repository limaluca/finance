"""Checks for the Telegram summary card: numbers, rendering, safe publishing.

Uses a temporary SQLite database and fake transports, so it never opens the
personal finance database and never talks to Telegram.

    tools/check_publish.py
"""

import io
import json
import sys
import tempfile
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PIL import Image  # noqa: E402

from app import (cardstyles, chart, cloud, config, db, reporting,  # noqa: E402
                 snapshot, telegram)

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def run() -> int:
    checks = 0
    failures = 0

    def check(name: str, condition: bool, detail: str = "") -> None:
        nonlocal checks, failures
        checks += 1
        failures += 0 if condition else 1
        suffix = f" ({detail})" if detail and not condition else ""
        print(f"  {name}: {'ok' if condition else 'FAILED'}{suffix}")

    print("\nTelegram summary checks (temporary database)")
    old_db_path = config.DB_PATH
    old_token = config.TELEGRAM_BOT_TOKEN
    old_chat = config.TELEGRAM_CHAT_ID
    old_worker_url = config.WORKER_URL
    old_worker_token = config.WORKER_TOKEN
    try:
        config.WORKER_URL, config.WORKER_TOKEN = "", ""
        with tempfile.TemporaryDirectory(prefix="finance-publish-") as temp:
            config.DB_PATH = Path(temp) / "publish.db"
            db.init_db()

            today = date.today()
            month = today.strftime("%Y-%m")
            statement_month = reporting.statement_month_for(month, today)
            from app import statement

            _, period_end = statement.statement_period(
                statement_month, bank="Itaú")
            db.insert_transactions([{
                "occurred_on": period_end, "occurred_time": None,
                "merchant": "Mercado Teste", "amount_cents": 5000,
                "currency": "BRL", "category": "Groceries", "bank": "Itaú",
                "is_subscription": False, "subscription_id": None,
                "notes": None, "import_id": None, "raw_line": None,
            }])
            db.create_installment("Plano teste", 10000, 3, month, "Itaú")
            db.create_subscription("Serviço teste", 12900, "Itaú")
            db.create_fixed_expense("Conta teste", 1500)
            # A saved import makes the freshness line meaningful.
            import_id = db.create_import(
                "test.jpg", "test.jpg", "apple-vision", "raw", "{}")
            db.set_import_status(import_id, "saved")

            view = reporting.month_view(month, today)
            itau = next(card for card in view["cards"] if card["bank"] == "Itaú")
            check("card purchases net of refunds",
                  itau["purchases_cents"] == 5000, str(itau))
            check("card installments on the open bill",
                  itau["installments_cents"] == 10000, str(itau))
            check("card bill total adds both",
                  itau["total_cents"] == 15000, str(itau))
            parts = view["components"]
            check("monthly components match the app",
                  parts["monthly_total"] == 5000 + 10000 + 12900 + 1500,
                  str(parts["monthly_total"]))
            check("freshness is zero days after an import",
                  view["days_stale"] == 0, str(view["days_stale"]))
            check("top categories are ranked",
                  view["top_categories"][0]["category"] == "Groceries")
            check("six upcoming months are provided",
                  len(view["installment_months"]) == 6)
            check("upcoming months carry the remaining balance",
                  all("pending_cents" in row
                      for row in view["installment_months"])
                  and view["installments_pending_cents"] >= 0)
            check("income is unset by default", view["income_cents"] is None)

            text = snapshot.render_text(view)
            check("message has the summary headings",
                  "BANCOS" in text and "TOTAL DO MES" in text)
            check("message shows the card total", "150,00" in text)
            check("message shows the month total", "294,00" in text)
            check("message fits one Telegram message",
                  len(text) <= telegram.MAX_TEXT, str(len(text)))
            check("plain text has no markup",
                  "<pre>" not in snapshot.to_plain(text))

            # --- the Win98 card -----------------------------------------
            png = chart.render_summary_png(view)
            check("card is a PNG", png.startswith(PNG_MAGIC))
            card = Image.open(io.BytesIO(png))
            check("card is portrait 1080x1440", card.size == (1080, 1440),
                  str(card.size))
            check("card is phone-sized", len(png) < 5 * 1024 * 1024,
                  str(len(png)))
            for style in cardstyles.STYLES:
                try:
                    data = chart.render_summary_png(view, style=style)
                except Exception as exc:  # noqa: BLE001 - reported below
                    check(f"{style} renders", False, str(exc))
                    continue
                check(f"{style} renders",
                      data.startswith(PNG_MAGIC)
                      and len(data) < 5 * 1024 * 1024)
            caption = chart.caption_for(view)
            check("caption fits Telegram", len(caption) <= telegram.MAX_CAPTION,
                  str(len(caption)))
            check("caption carries freshness", "Atualizado" in caption)
            check("card renders without income",
                  chart.render_summary_png(view).startswith(PNG_MAGIC))

            db.set_setting(reporting.INCOME_KEY, "10000")   # R$ 100,00
            db.set_setting(reporting.SAVINGS_KEY, "50000")
            poor = reporting.month_view(month, today)
            check("free money can go negative", poor["free_cents"] < 0,
                  str(poor["free_cents"]))
            check("card renders when over budget",
                  chart.render_summary_png(poor).startswith(PNG_MAGIC))
            check("savings are picked up", poor["savings_cents"] == 50000)

            db.set_setting(reporting.INCOME_KEY, "500000")  # R$ 5.000,00
            rich = reporting.month_view(month, today)
            rich_caption = chart.caption_for(rich)
            check("caption shows the committed share, not income",
                  "% comprometido" in rich_caption
                  and "5.000,00" not in rich_caption, rich_caption)
            check("committed percentage is computed from income",
                  cardstyles._pct(rich) == 6, str(cardstyles._pct(rich)))

            # A bank with only a subscription must still appear on the card.
            db.create_subscription("Outro banco", 5000, "C6")
            with_subs = reporting.month_view(month, today)
            c6 = next((card for card in with_subs["cards"]
                       if card["bank"] == "C6"), None)
            check("subscription-only bank is listed",
                  c6 is not None and c6["total_cents"] == 0
                  and c6["subscriptions_cents"] == 5000, str(c6))
            totals = [card["total_cents"] for card in with_subs["cards"]]
            check("banks are sorted biggest bill first",
                  totals == sorted(totals, reverse=True), str(totals))
            check("card renders with five banks",
                  chart.render_summary_png(with_subs).startswith(PNG_MAGIC))

            # --- publishing ---------------------------------------------
            photos: list[tuple[bytes, str]] = []
            texts: list[str] = []
            config.TELEGRAM_BOT_TOKEN = "test-token"
            config.TELEGRAM_CHAT_ID = "12345"

            first = telegram.publish(month=month, image=True,
                                     photo_transport=lambda p, c: photos.append((p, c)),
                                     transport=texts.append)
            check("publish sends the card", first.get("sent") is True
                  and first.get("mode") == "image" and len(photos) == 1,
                  str(first))
            second = telegram.publish(month=month, image=True,
                                      photo_transport=lambda p, c: photos.append((p, c)),
                                      transport=texts.append)
            check("unchanged card is skipped",
                  second.get("sent") is False and len(photos) == 1, str(second))
            third = telegram.publish(month=month, force=True, image=True,
                                     photo_transport=lambda p, c: photos.append((p, c)),
                                     transport=texts.append)
            check("force resends the card", third.get("sent") is True
                  and len(photos) == 2)
            check("no text message alongside the card", texts == [])

            text_send = telegram.publish(month=month, transport=texts.append,
                                         photo_transport=lambda p, c: photos.append((p, c)))
            check("publishing defaults to text", text_send.get("mode") == "text"
                  and len(texts) == 1 and len(photos) == 2, str(text_send))
            repeat = telegram.publish(month=month, transport=texts.append,
                                      photo_transport=lambda p, c: photos.append((p, c)))
            check("unchanged text is skipped",
                  repeat.get("sent") is False and len(texts) == 1, str(repeat))
            check("mode is part of the de-duplication key",
                  telegram.publish(month=month, image=True,
                                   photo_transport=lambda p, c: photos.append((p, c)),
                                   transport=texts.append).get("sent") is True
                  and len(photos) == 3)
            check("last send time is stored",
                  bool(db.get_setting(telegram.LAST_SENT_KEY)))

            # --- the always-on Worker snapshot ----------------------------
            check("Telegram photo id is read from the last photo",
                  telegram._photo_file_id(
                      {"photo": [{"file_id": "small"}, {"file_id": "big"}]}) == "big")
            payload = cloud.build_payload(rich, photo_file_id="FILE123")
            encoded = json.dumps(payload)
            check("snapshot never carries the income",
                  "income" not in encoded.lower())
            check("snapshot carries the month total",
                  payload["total_cents"] == rich["components"]["monthly_total"])
            check("snapshot carries the card file id",
                  payload["photo_file_id"] == "FILE123")
            check("snapshot lists every active bank",
                  len(payload["cards"]) == len(cardstyles._banks(rich)))
            check("snapshot months carry the balance",
                  all("pending_cents" in row for row in payload["months"]))

            old_url, old_worker = config.WORKER_URL, config.WORKER_TOKEN
            config.WORKER_URL, config.WORKER_TOKEN = "https://worker.test", "secret"
            seen: dict = {}

            def fake_upload(url, headers, body):
                seen.update(url=url, headers=headers, body=json.loads(body))

            cloud.upload(rich, "FILE123", transport=fake_upload)
            check("upload posts to /publish",
                  seen.get("url") == "https://worker.test/publish", str(seen.get("url")))
            check("upload sends the bearer token",
                  seen.get("headers", {}).get("Authorization") == "Bearer secret")
            check("upload body matches the snapshot",
                  seen.get("body", {}).get("month") == rich["month"])
            config.WORKER_URL, config.WORKER_TOKEN = old_url, old_worker
            config.WORKER_URL, config.WORKER_TOKEN = "", ""
            check("upload is inert without a worker",
                  cloud.configured() is False
                  and cloud.upload(rich)["uploaded"] is False)
            config.WORKER_URL, config.WORKER_TOKEN = old_url, old_worker

            config.TELEGRAM_BOT_TOKEN = ""
            try:
                telegram.send_message("x")
            except telegram.TelegramError as exc:
                check("missing token is a clear error",
                      "TELEGRAM_BOT_TOKEN" in str(exc))
            else:
                check("missing token is a clear error", False)

            config.TELEGRAM_BOT_TOKEN = "test-token"
            messages: list[str] = []
            from app import main

            # Force the "changed" path and swap the sender, so the import hook
            # is checked without any network call. Publishing is text now.
            db.set_setting(telegram.LAST_HASH_KEY, "stale")
            original_send = telegram.send_message
            telegram.send_message = lambda text, *a, **kw: messages.append(text) or {}
            try:
                main._publish_after_import()
            finally:
                telegram.send_message = original_send
            check("import hook publishes text", len(messages) == 1)
    finally:
        config.DB_PATH = old_db_path
        config.TELEGRAM_BOT_TOKEN = old_token
        config.TELEGRAM_CHAT_ID = old_chat
        config.WORKER_URL = old_worker_url
        config.WORKER_TOKEN = old_worker_token

    print(f"\nTelegram summary checks: {checks - failures}/{checks} passed")
    return failures


if __name__ == "__main__":
    raise SystemExit(run())
