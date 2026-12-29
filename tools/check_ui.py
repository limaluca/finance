"""Checks for navigation clarity and UI layout fixes.

Temporary database only; never touches the personal one.
"""

import asyncio
import sys
import tempfile
from datetime import date, timedelta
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
            old_day = (date.today() - timedelta(days=400)).isoformat()
            db.insert_transactions([{
                "occurred_on": date.today().isoformat(), "occurred_time": None,
                "merchant": "Mercado teste", "amount_cents": 2500,
                "currency": "BRL", "category": "Groceries", "bank": "Itaú",
                "is_subscription": False, "subscription_id": None,
                "notes": None, "import_id": None, "raw_line": None,
            }, {
                "occurred_on": old_day, "occurred_time": None,
                "merchant": "Hotel antigo", "amount_cents": 5000,
                "currency": "BRL", "category": "Travel", "bank": "Inter",
                "is_subscription": False, "subscription_id": None,
                "notes": None, "import_id": None, "raw_line": None,
            }])
            tx = db.list_transactions()[0]
            tx_id = tx["id"]

            default_body = main.dashboard(_request("/")).body.decode("utf-8")
            all_body = main.dashboard(_request("/", query="period=all")).body.decode("utf-8")
            old_month = old_day[:7]
            month_query = urlencode({"period": "months", "start_month": old_month,
                                     "end_month": old_month})
            old_body = main.dashboard(_request("/", query=month_query)).body.decode("utf-8")
            check("Gastos uses month selectors with data months and presets",
                  '<select name="statement"' not in default_body
                  and '<select name="start_month"' in default_body
                  and '<select name="end_month"' in default_body
                  and 'type="date" name="start"' not in default_body
                  and "Fatura aberta" in default_body and "Todo o período" in default_body
                  and "Exportar tudo" not in default_body)
            check("all-time and month-range filters update the expense list",
                  "Mercado teste" in default_body and "Hotel antigo" not in default_body
                  and "Mercado teste" in all_body and "Hotel antigo" in all_body
                  and "Hotel antigo" in old_body and "Mercado teste" not in old_body)
            default_panel = default_body.split('<section class="filter-panel"', 1)[1].split("</section>", 1)[0]
            all_panel = all_body.split('<section class="filter-panel"', 1)[1].split("</section>", 1)[0]
            check("filter choices come only from banks/categories in the current range",
                  ">Supermercado</a>" in default_panel
                  and ">Viagem</a>" not in default_panel
                  and 'value="Itaú"' in default_panel and 'value="Inter"' not in default_panel
                  and ">Viagem</a>" in all_panel and ">Supermercado</a>" in all_panel
                  and ">Pets</a>" not in all_panel
                  and 'value="BB"' not in all_panel)
            check("filter groups and categories share one aligned chip layout",
                  'category-tags filter-chips' in default_panel
                  and 'class="filter-chip' in default_panel
                  and 'class="filter-group-title">Período</h2>' in default_panel
                  and 'class="filter-group-title">Categoria</h2>' in default_panel
                  and 'class="filter-group-title">Filtros adicionais</h2>' in default_panel
                  and 'category-tags-label' not in default_panel
                  and "MÊS INICIAL" not in default_panel
                  and "<legend>Período e filtros</legend>" not in default_body
                  and "<h2>Por categoria</h2>" not in default_body
                  and "<h2>Por categoria</h2>" not in all_body)
            category_filtered = main.dashboard(_request(
                "/", query=urlencode({"category": "Groceries"}))).body.decode("utf-8")
            check("selecting a category tag filters the data and totals",
                  "Mercado teste" in category_filtered
                  and "Hotel antigo" not in category_filtered
                  and "Groceries" in category_filtered
                  and "Supermercado" in category_filtered
                  and "R$ 25,00" in category_filtered)
            check("month selectors only offer months present in the data",
                  f'value="{old_month}"' in all_panel
                  and f'value="{date.today().strftime("%Y-%m")}"' in all_panel
                  and '<option value="2020-01"' not in all_panel)
            export_all = main.export_csv(_request("/export.csv", query="period=all"))
            export_old = main.export_csv(_request(
                "/export.csv", query=month_query))
            export_bank = main.export_csv(_request(
                "/export.csv", query="period=all&bank=Inter"))
            check("CSV export follows all-time, month range and bank filters",
                  "Hotel antigo" in export_all.body.decode()
                  and "Mercado teste" in export_all.body.decode()
                  and "Hotel antigo" in export_old.body.decode()
                  and "Mercado teste" not in export_old.body.decode()
                  and "Hotel antigo" in export_bank.body.decode()
                  and "Mercado teste" not in export_bank.body.decode()
                  and "spending-all.csv" in export_all.headers.get("content-disposition", "")
                  and f"spending-{old_month}_{old_month}.csv" in export_old.headers.get("content-disposition", ""))
            check("Gastos filters update through partial content without a page reload",
                  'id="dashboard-content"' in default_body
                  and 'id="spending-filters"' in default_body
                  and "fetch(url" in default_body and "history.pushState" in default_body)
            check("category tags are filter chips, not underlined text",
                  'class="filter-chip' in default_body
                  and 'href="/?category=' in default_body)
            base_css = (Path(__file__).resolve().parent.parent / "app" / "static" / "style.css").read_text()
            check("numeric table headers align with right-aligned values",
                  "table.grid th.num { text-align: right; }" in base_css)
            check("filter panels share the aligned chip and field component",
                  ".filter-panel" in base_css and ".filter-group-title" in base_css
                  and ".filter-chip::before" in base_css
                  and ".filter-fields" in base_css and ".filter-summary" in base_css)
            check("page guidance and section notes have dedicated layout styles",
                  ".page-guide" in base_css and ".section-note" in base_css
                  and ".notice-copy" in base_css and ".cycle-list" in base_css)

            installments_html = main.installments_page(
                _request("/installments")).body.decode("utf-8")
            subscriptions_html = main.subscriptions_page(
                _request("/subscriptions")).body.decode("utf-8")
            check("Parcelas and Assinaturas use the same filter panel pattern",
                  'id="installment-filters-panel"' in installments_html
                  and 'id="subscription-filter-panel"' in subscriptions_html
                  and 'class="filter-group-title"' in installments_html
                  and 'class="filter-group-title"' in subscriptions_html
                  and 'class="filter-chip' in installments_html
                  and 'class="filter-chip' in subscriptions_html
                  and "<legend>Filtro</legend>" not in installments_html
                  and "<legend>Filtro</legend>" not in subscriptions_html)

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
            check("Settings offers one-off extra income entries",
                  "Outras rendas" in rules_body
                  and 'action="/settings/incomes/new"' in rules_body)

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

            db.set_setting(main.OVERVIEW_INCOME_KEY, "500000")
            created_income = asyncio.run(main.create_income_entry(_request(
                "/settings/incomes/new", form={
                    "description": "Bônus", "amount": "1.500,00", "month": month})))
            entries = db.list_income_entries(month)
            check("extra income can be added through Settings",
                  created_income.status_code == 303 and len(entries) == 1
                  and entries[0]["description"] == "Bônus"
                  and entries[0]["amount_cents"] == 150000)
            edited_income = asyncio.run(main.edit_income_entry(_request(
                f"/settings/incomes/{entries[0]['id']}/edit", form={
                    "description": "PLR", "amount": "2.000,00", "month": month}),
                entries[0]["id"]))
            check("extra income can be edited through Settings",
                  edited_income.status_code == 303
                  and db.get_income_entry(entries[0]["id"])["description"] == "PLR"
                  and db.get_income_entry(entries[0]["id"])["amount_cents"] == 200000)
            bad_income = asyncio.run(main.create_income_entry(_request(
                "/settings/incomes/new", form={
                    "description": "Zero", "amount": "0", "month": month})))
            check("invalid extra income is refused",
                  bad_income.status_code == 303 and "error=" in bad_income.headers["location"]
                  and len(db.list_income_entries(month)) == 1)
            db.create_verba("Férias do mês", 20000, f"{month}-01", f"{month}-05")
            overview_body = main.overview_page(_request(
                "/overview", query=f"month={month}")).body.decode("utf-8")
            check("Overview totals salary, extra income and Férias in the start month",
                  "Renda no mês" in overview_body
                  and "R$ 7.200,00" in overview_body
                  and "PLR" in overview_body
                  and "Férias — Férias do mês" in overview_body)
            check("instructional copy is grouped into guides and notes",
                  'class="page-guide"' in rules_body
                  and 'class="section-note"' in rules_body
                  and 'class="page-guide"' in installments_html
                  and 'class="page-guide"' in overview_body
                  and 'class="cycle-list"' in overview_body
                  and 'class="section-note"' in default_body)
            next_overview = main.overview_page(_request(
                "/overview", query=f"month={next_month}")).body.decode("utf-8")
            check("Extra income and Férias stay out of other months",
                  "R$ 5.000,00" in next_overview
                  and "PLR" not in next_overview
                  and "Férias — Férias do mês" not in next_overview)
            removed_income = main.delete_income_entry(entries[0]["id"])
            check("extra income can be removed",
                  removed_income.status_code == 303
                  and db.list_income_entries(month) == [])
    finally:
        config.DB_PATH, config.UPLOAD_DIR = old_db, old_uploads

    print(f"\nNavigation and UI checks: {checks - failures}/{checks} passed")
    return failures


if __name__ == "__main__":
    raise SystemExit(run())
