"""Small isolated checks for the Overview proof of concept.

Uses the project's executable-check style and a temporary SQLite database.
Never opens the personal finance database.
"""
from __future__ import annotations

import hashlib
import sqlite3
import tempfile
import time
import asyncio
from datetime import date
from pathlib import Path
from urllib.parse import urlencode


def _logical_db_hash(path: Path) -> str:
    conn = sqlite3.connect(path)
    tables = [row[0] for row in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
    payload = []
    for table in tables:
        columns = [row[1] for row in conn.execute(f"PRAGMA table_info({table})")]
        rows = conn.execute(f"SELECT * FROM {table} ORDER BY rowid").fetchall()
        payload.append((table, columns, rows))
    conn.close()
    return hashlib.sha256(repr(payload).encode()).hexdigest()


def run() -> int:
    from starlette.requests import Request

    from app import config, db, flow as flow_mod, main

    checks = 0
    failures = 0

    def check(name: str, condition: bool) -> None:
        nonlocal checks, failures
        checks += 1
        failures += 0 if condition else 1
        print(f"  {name}: {'ok' if condition else 'FAILED'}")

    def make_request(path: str, query: str = "", form: dict | None = None) -> Request:
        body = urlencode(form or {}).encode() if form is not None else b""
        headers = [(b"host", b"testserver")]
        if form is not None:
            headers.extend([(b"content-type", b"application/x-www-form-urlencoded"),
                            (b"content-length", str(len(body)).encode())])
        scope = {
            "type": "http", "asgi": {"version": "3.0", "spec_version": "2.3"},
            "http_version": "1.1", "method": "POST" if form is not None else "GET",
            "scheme": "http", "path": path, "raw_path": path.encode(),
            "query_string": query.encode(), "headers": headers,
            "client": ("127.0.0.1", 1234), "server": ("testserver", 80),
            "app": main.app, "router": main.app.router,
        }
        delivered = False
        async def receive():
            nonlocal delivered
            if not delivered:
                delivered = True
                return {"type": "http.request", "body": body, "more_body": False}
            return {"type": "http.disconnect"}
        return Request(scope, receive)

    print("\nOverview checks (temporary database)")
    for raw, expected in (("1.234,56", 123456), ("1234.56", 123456),
                          ("R$ 1.234,56", 123456)):
        amount, error = main.parse_optional_positive_cents(raw)
        check(f"parse {raw}", amount == expected and error is None)
    check("blank amount means unset",
          main.parse_optional_positive_cents("") == (None, None))
    check("zero and negative rejected",
          all(main.parse_optional_positive_cents(v)[1]
              for v in ("0", "-1,00", "not money")))

    old_db_path = config.DB_PATH
    try:
        with tempfile.TemporaryDirectory(prefix="finance-overview-") as temp:
            test_db = Path(temp) / "overview.db"
            config.DB_PATH = test_db
            db.init_db()

            today = date.today()
            month = today.strftime("%Y-%m")
            sub_id = db.create_subscription("Monthly service", 12900, "Itaú")
            from app import statement
            for bank, amount in (("Itaú", 5000), ("Inter", 3000)):
                _, period_end = statement.statement_period(
                    main._summary_statement_month(month, today), bank=bank)
                db.insert_transactions([{
                    "occurred_on": period_end, "occurred_time": None,
                    "merchant": f"Test purchase {bank}", "amount_cents": amount,
                    "currency": "BRL", "category": "Food & Dining", "bank": bank,
                    "is_subscription": False, "subscription_id": None,
                    "notes": None, "import_id": None, "raw_line": None,
                }])
            _, subscription_date = statement.statement_period(
                main._summary_statement_month(month, today), bank="Itaú")
            db.insert_transactions([{
                "occurred_on": subscription_date, "occurred_time": None,
                "merchant": "Monthly service", "amount_cents": 12900,
                "currency": "BRL", "category": "Subscriptions", "bank": "Itaú",
                "is_subscription": True, "subscription_id": sub_id,
                "notes": None, "import_id": None, "raw_line": None,
            }])
            db.create_installment("Test plan", 10000, 3, month, "Itaú")
            fixed_id = db.create_fixed_expense("Test bill", 1500)
            db.set_fixed_expense_paid(fixed_id, month, True)

            started = time.perf_counter()
            response = main.overview_page(make_request("/overview", f"month={month}"))
            response_text = response.body.decode("utf-8")
            elapsed_ms = (time.perf_counter() - started) * 1000
            check("overview route renders", response.status_code == 200)
            check("installments section shows ending-plan cards and month chips",
                  'class="ending-plan-card"' in response_text
                  and 'class="installment-timeline"' in response_text
                  and 'class="ending-chip">Test plan</span>' in response_text)
            check("Summary total includes the four existing components",
                  "R$ 324,00" in response_text)
            check("empty income and savings states",
                  "Defina sua renda em" in response_text
                  and "Adicione sua poupança em" in response_text)
            check("phone viewport metadata exists",
                  'name="viewport"' in response_text)

            settings = main.settings_page(make_request("/settings"))
            check("settings form fields render",
                  'name="monthly_income"' in settings.body.decode()
                  and 'name="savings_amount"' in settings.body.decode())
            saved = asyncio.run(main.save_overview_settings(make_request(
                "/settings/overview", form={
                    "monthly_income": "5.000,00", "savings_amount": "12.345,67"})))
            updated = main.overview_page(make_request("/overview", f"month={month}"))
            updated_text = updated.body.decode("utf-8")
            check("settings apply on next request",
                  saved.status_code == 303 and "R$ 5.000,00" in updated_text
                  and "R$ 12.345,67" in updated_text)
            check("income margin uses Summary total", "R$ 4.676,00" in updated_text)
            check("Overview shows the money flow with income, expenses and leftover",
                  'id="money-flow"' in updated_text
                  and '<svg class="flow-svg"' in updated_text
                  and "Sobra do mês" in updated_text
                  and "R$ 5.000,00" in updated_text
                  and "R$ 324,00" in updated_text
                  and "R$ 4.676,00" in updated_text
                  and "Ver valores do fluxo" in updated_text)
            check("flow branches list categories and commitments",
                  "Alimentação" in updated_text
                  and "Parcelas" in updated_text
                  and "Assinaturas" in updated_text
                  and "Despesas fixas" in updated_text)

            invalid = asyncio.run(main.save_overview_settings(make_request(
                "/settings/overview", form={
                    "monthly_income": "0", "savings_amount": "-2,00"})))
            check("invalid values rejected without overwriting settings",
                  invalid.status_code == 303
                  and db.get_setting(main.OVERVIEW_INCOME_KEY) == "500000"
                  and db.get_setting(main.OVERVIEW_SAVINGS_KEY) == "1234567")

            before = _logical_db_hash(test_db)
            page_repeat = main.overview_page(make_request("/overview", f"month={month}"))
            after = _logical_db_hash(test_db)
            check("Overview GET is logically read-only",
                  page_repeat.status_code == 200 and before == after)

            db.delete_settings(main.OVERVIEW_INCOME_KEY, main.OVERVIEW_SAVINGS_KEY)
            cleared = main.overview_page(make_request("/overview", f"month={month}")).body.decode()
            check("cleared settings show empty messages",
                  "Defina sua renda em" in cleared and "Adicione sua poupança em" in cleared)
            check("without income the flow starts at the month total",
                  "Total do mês" in cleared and "Sem renda definida" in cleared
                  and "Sobra do mês" not in cleared)

            def parts(card=0, inst=0, sub=0, fixed=0):
                return {"card_expenses_for_total": card,
                        "installments": {"monthly_cents": inst},
                        "subscriptions": {"monthly_cents": sub},
                        "fixed": {"monthly_cents": fixed},
                        "monthly_total": card + inst + sub + fixed}

            empty_flow = flow_mod.build_flow(parts(), [], None)
            check("an empty month has a truthful flow empty state",
                  empty_flow["empty"] is True)
            income_only = flow_mod.build_flow(parts(), [], 500000)
            check("income without spending shows no fake expense branches",
                  income_only["only_income"] is True and not income_only["branches"])
            over = flow_mod.build_flow(parts(card=10000), [], 5000)
            check("spending above income warns instead of drawing negative savings",
                  over["over_cents"] == 5000 and over["saved"] is None
                  and over["over_text"] == "R$ 50,00")
            no_income = flow_mod.build_flow(parts(card=8000, fixed=2000), [], None)
            check("no income starts from the month total",
                  no_income["has_income"] is False
                  and no_income["source"]["label"] == "Total do mês"
                  and no_income["expenses"]["amount_cents"] == 10000)
            category_txs = [
                {"category": f"Category {index}", "amount_cents": (9 - index) * 100,
                 "installment_id": None, "is_subscription": 0}
                for index in range(8)
            ]
            grouped = flow_mod.build_flow(parts(card=sum(t["amount_cents"] for t in category_txs)),
                                          category_txs, 100000)
            labels = [branch["label"] for branch in grouped["branches"]]
            check("extra categories fold into Outros (cartão)",
                  len(grouped["branches"]) == 7
                  and "Outros (cartão)" in labels
                  and sum(branch["cents"] for branch in grouped["branches"]) == 4400)
            print(f"  temporary-database page load: {elapsed_ms:.1f} ms")
    except Exception as exc:
        failures += 1
        checks += 1
        print(f"  isolated integration checks: FAILED ({type(exc).__name__})")
    finally:
        config.DB_PATH = old_db_path

    print(f"  Overview checks: {checks - failures}/{checks} passed")
    return failures
