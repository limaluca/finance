"""Checks for navigation clarity and UI layout fixes.

Temporary database only; never touches the personal one.
"""

import asyncio
import sys
import tempfile
from datetime import date
from pathlib import Path
from urllib.parse import urlencode

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from starlette.requests import Request  # noqa: E402

from app import commitments, config, db, main  # noqa: E402


def _request(path: str, *, query: str = "", form: dict | None = None) -> Request:
    method = "POST" if form is not None else "GET"
    body = urlencode(form or {}, doseq=True).encode() if form is not None else b""
    headers = [(b"host", b"testserver")]
    if form is not None:
        headers += [(b"content-type", b"application/x-www-form-urlencoded"),
                    (b"content-length", str(len(body)).encode())]
    scope = {"type": "http", "asgi": {"version": "3.0", "spec_version": "2.3"},
             "http_version": "1.1", "method": method, "scheme": "http",
             "path": path, "raw_path": path.encode(), "query_string": query.encode(),
             "headers": headers, "client": ("127.0.0.1", 1),
             "server": ("testserver", 80), "app": main.app,
             "router": main.app.router}
    delivered = False

    async def receive():
        nonlocal delivered
        if not delivered:
            delivered = True
            return {"type": "http.request", "body": body, "more_body": False}
        return {"type": "http.disconnect"}

    return Request(scope, receive)


def run() -> int:
    checks = 0
    failures = 0

    def check(name: str, condition: bool, detail: str = "") -> None:
        nonlocal checks, failures
        checks += 1
        failures += 0 if condition else 1
        suffix = f" ({detail})" if detail and not condition else ""
        print(f"  {name}: {'ok' if condition else 'FAILED'}{suffix}")

    print("\nNavigation and UI checks (temporary database)")
    old_db, old_uploads = config.DB_PATH, config.UPLOAD_DIR
    try:
        with tempfile.TemporaryDirectory(prefix="finance-ui-") as temp:
            config.DB_PATH = Path(temp) / "ui.db"
            config.UPLOAD_DIR = Path(temp) / "uploads"
            config.UPLOAD_DIR.mkdir()
            db.init_db()
            db.insert_transactions([{
                "occurred_on": date.today().isoformat(), "occurred_time": None,
                "merchant": "Mercado teste", "amount_cents": 2500,
                "currency": "BRL", "category": "Groceries", "bank": "Itaú",
                "is_subscription": False, "subscription_id": None,
                "notes": None, "import_id": None, "raw_line": None,
            }])
            tx = db.list_transactions()[0]
            tx_id = tx["id"]

            dash = main.dashboard(_request("/", query="statement=2027-01"))
            dash_body = dash.body.decode("utf-8")
            check("transaction edit links carry the current list as return path",
                  f'/transactions/{tx_id}/edit?return_to=' in dash_body)

            back = "/?statement=2027-01"
            edit = main.edit_transaction_form(_request(
                f"/transactions/{tx_id}/edit",
                query=urlencode({"return_to": back})), tx_id)
            edit_body = edit.body.decode("utf-8")
            check("edit page has a clear top button back to Gastos",
                  "Voltar para Gastos" in edit_body
                  and f'href="{back}"' in edit_body
                  and 'page-back' in edit_body)
            check("edit form keeps the return path for save and validation",
                  f'name="return_to" value="{back}"' in edit_body
                  and f'href="{back}">Cancelar e voltar</a>' in edit_body)

            filtered = {"statement": "2027-01", "category": "Groceries"}
            saved = asyncio.run(main.edit_transaction(
                _request(f"/transactions/{tx_id}/edit", form={
                    "return_to": "/?" + urlencode(filtered),
                    "date": date.today().isoformat(), "time": "",
                    "merchant": "Mercado teste", "amount": "25,00",
                    "bank": "Itaú", "category": "Groceries",
                    "verba_id": "",
                }), tx_id))
            check("saving an edited transaction returns to the filtered list",
                  saved.status_code == 303
                  and saved.headers["location"].startswith(
                      "/?statement=2027-01&category=Groceries&notice="))

            invalid = asyncio.run(main.edit_transaction(
                _request(f"/transactions/{tx_id}/edit", form={
                    "return_to": back, "merchant": "", "amount": "25,00",
                    "date": date.today().isoformat(),
                }), tx_id))
            check("validation error keeps the return path on the edit page",
                  invalid.status_code == 303
                  and invalid.headers["location"].startswith(
                      f"/transactions/{tx_id}/edit?return_to=")
                  and "error=" in invalid.headers["location"])

            unsafe = main.edit_transaction_form(_request(
                f"/transactions/{tx_id}/edit",
                query=urlencode({"return_to": "https://evil.example/"})), tx_id)
            check("external return paths fall back to Gastos",
                  'href="/"' in unsafe.body.decode("utf-8"))

            ferias_body = main.verbas_page(_request("/ferias")).body.decode("utf-8")
            csv_body = main.import_csv_form(_request("/import-csv")).body.decode("utf-8")
            upload_body = main.upload_form(_request("/upload")).body.decode("utf-8")
            check("secondary pages have an explicit back link to Settings",
                  'Voltar para Configurações' in ferias_body
                  and 'Voltar para Configurações' in csv_body
                  and 'Voltar para Configurações' in upload_body
                  and 'href="/settings"' in ferias_body
                  and 'href="/settings"' in csv_body
                  and 'href="/settings"' in upload_body)

            db.save_merchant_rule("padaria central", "Food & Dining")
            rules_body = main.settings_page(_request("/settings")).body.decode("utf-8")
            check("category rules use a collapsible, readable table",
                  'class="category-rules-panel"' in rules_body
                  and 'rule-list-table' in rules_body
                  and 'class="rule-pattern">padaria central</code>' in rules_body
                  and 'class="category-chip">Alimentação</span>' in rules_body
                  and 'class="rule-edit"' in rules_body
                  and 'row-action danger">excluir</button>' in rules_body
                  and 'class="form-row add-rule-form"' in rules_body)

            summary = main.summary_page(_request("/summary")).body.decode("utf-8")
            month = commitments.this_month()
            prev_month = db.shift_month(month, -1)
            next_month = db.shift_month(month, 1)
            monthbar = summary.split('<div class="monthbar">', 1)[1].split(
                "</div>", 1)[0]
            check("Summary month bar uses the same month-title format on all buttons",
                  main.month_title(prev_month) in monthbar
                  and main.month_title(month) in monthbar
                  and main.month_title(next_month) in monthbar
                  and "&laquo; " + main.month_title(prev_month) in monthbar
                  and main.month_title(next_month) + " &raquo;" in monthbar)
            check("Summary cards keep currency values together",
                  'class="nowrap"' in summary)
            check("wide tables have a responsive horizontal-scroll wrapper",
                  'class="table-scroll"' in summary
                  and 'class="table-scroll"' in dash_body)
            check("Summary removes the bottom status bar and footer clutter",
                  'class="statusbar"' not in summary
                  and 'class="footer"' not in summary
                  and 'status-meta' not in summary
                  and 'melhor visualizado em 1024x768' not in summary)
            dashboard_body = main.dashboard(_request("/")).body.decode("utf-8")
            check("bottom status bar and footer are gone across pages",
                  'class="statusbar"' not in dashboard_body
                  and 'class="footer"' not in dashboard_body)
    finally:
        config.DB_PATH, config.UPLOAD_DIR = old_db, old_uploads

    print(f"\nNavigation and UI checks: {checks - failures}/{checks} passed")
    return failures


if __name__ == "__main__":
    raise SystemExit(run())
