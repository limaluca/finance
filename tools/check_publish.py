"""Checks for the Telegram summary: numbers, rendering, and safe publishing.

Uses a temporary SQLite database and a fake transport, so it never opens the
personal finance database and never talks to Telegram.

    tools/check_publish.py
"""

import tempfile
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import config, db, reporting, snapshot, telegram  # noqa: E402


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
    try:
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

            text = snapshot.render_text(view)
            check("message names the open bill", "fatura em aberto" in text)
            check("message shows the card total", "150,00" in text)
            check("message shows the month total", "294,00" in text)
            check("message fits one Telegram message",
                  len(text) <= telegram.MAX_TEXT, str(len(text)))
            check("plain text has no markup",
                  "<pre>" not in snapshot.to_plain(text))

            sent: list[str] = []
            config.TELEGRAM_BOT_TOKEN = "test-token"
            config.TELEGRAM_CHAT_ID = "12345"
            first = telegram.publish(month=month, transport=sent.append)
            check("publish sends once", first.get("sent") is True
                  and len(sent) == 1, str(first))
            second = telegram.publish(month=month, transport=sent.append)
            check("unchanged summary is skipped",
                  second.get("sent") is False and len(sent) == 1, str(second))
            third = telegram.publish(month=month, force=True,
                                     transport=sent.append)
            check("force resends", third.get("sent") is True and len(sent) == 2)
            check("last send time is stored",
                  bool(db.get_setting(telegram.LAST_SENT_KEY)))

            config.TELEGRAM_BOT_TOKEN = ""
            try:
                telegram.send_message("x")
            except telegram.TelegramError as exc:
                check("missing token is a clear error",
                      "TELEGRAM_BOT_TOKEN" in str(exc))
            else:
                check("missing token is a clear error", False)

            config.TELEGRAM_BOT_TOKEN = "test-token"
            sent.clear()
            from app import main

            # Force the "changed" path and swap the transport, so the hook's
            # behaviour is checked without any network call.
            db.set_setting(telegram.LAST_HASH_KEY, "stale")
            original_send = telegram.send_message
            telegram.send_message = lambda text, *a, **kw: sent.append(text) or {}
            try:
                main._publish_after_import()
            finally:
                telegram.send_message = original_send
            check("import hook publishes with a token", len(sent) == 1)
    finally:
        config.DB_PATH = old_db_path
        config.TELEGRAM_BOT_TOKEN = old_token
        config.TELEGRAM_CHAT_ID = old_chat

    print(f"\nTelegram summary checks: {checks - failures}/{checks} passed")
    return failures


if __name__ == "__main__":
    raise SystemExit(run())
