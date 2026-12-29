"""Checks for the app themes (Calm, Pixel and the preserved Windows 98 look).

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

from app import config, db, main, themes  # noqa: E402


def _request(path: str, *, query: str = "", form: dict | None = None) -> Request:
    method = "POST" if form is not None else "GET"
    body = urlencode(form or {}, doseq=True).encode() if form is not None else b""
    headers = [(b"host", b"testserver")]
    if form is not None:
        headers += [(b"content-type", b"application/x-www-form-urlencoded"),
                    (b"content-length", str(len(body)).encode())]
    scope = {"type": "http", "asgi": {"version": "3.0", "spec_version": "2.3"},
             "http_version": "1.1", "method": method, "scheme": "http",
             "path": path, "raw_path": path.encode(),
             "query_string": query.encode(), "headers": headers,
             "client": ("127.0.0.1", 1), "server": ("testserver", 80),
             "app": main.app, "router": main.app.router}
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

    print("\nTheme checks (temporary database)")
    old_db, old_uploads = config.DB_PATH, config.UPLOAD_DIR
    try:
        with tempfile.TemporaryDirectory(prefix="finance-themes-") as temp:
            config.DB_PATH = Path(temp) / "themes.db"
            config.UPLOAD_DIR = Path(temp) / "uploads"
            config.UPLOAD_DIR.mkdir()
            db.init_db()

            check("three themes are registered",
                  [item["id"] for item in themes.THEMES]
                  == ["calm", "pixel", "win2001"])
            check("a fresh install starts on Calm",
                  themes.current_theme() == "calm")
            check("unknown theme values fall back to the default",
                  themes.normalize_theme("does-not-exist") == "calm")

            settings = main.settings_page(_request("/settings"))
            settings_body = settings.body.decode("utf-8")
            check("Settings offers all three themes",
                  'name="theme" value="calm"' in settings_body
                  and 'name="theme" value="pixel"' in settings_body
                  and 'name="theme" value="win2001"' in settings_body)
            check("Settings links to secondary Férias, capturas and CSV resources",
                  "Recursos secundários" in settings_body
                  and 'href="/ferias"' in settings_body
                  and 'href="/upload"' in settings_body
                  and 'href="/import-csv"' in settings_body
                  and "Importar CSV" in settings_body
                  and "Importar capturas" in settings_body)
            page = main.dashboard(_request("/")).body.decode("utf-8")
            check("Calm is rendered with its stylesheet",
                  'data-theme="calm"' in page
                  and "/static/themes/calm.css" in page)
            nav = page.split('<nav class="menubar"', 1)[1].split("</nav>", 1)[0]
            check("main menu hides Férias, capturas and Importar CSV",
                  'href="/ferias"' not in nav and 'href="/import-csv"' not in nav
                  and 'href="/upload"' not in nav
                  and "Férias" not in nav and "Importar CSV" not in nav
                  and "Importar capturas" not in nav
                  and 'href="/summary"' in nav and 'href="/settings"' in nav)
            rendered = {"calm": page}

            saved = asyncio.run(main.save_theme_setting(
                _request("/settings/theme", form={"theme": "pixel"})))
            check("saving Pixel through Settings works",
                  saved.status_code == 303
                  and db.get_setting(themes.SETTING_KEY) == "pixel")
            page = main.dashboard(_request("/")).body.decode("utf-8")
            rendered["pixel"] = page
            check("Pixel is rendered with its stylesheet and not Calm's",
                  'data-theme="pixel"' in page
                  and "/static/themes/pixel.css" in page
                  and "/static/themes/calm.css" not in page)
            settings_after = main.settings_page(
                _request("/settings")).body.decode("utf-8")
            check("Settings marks the saved theme as checked",
                  'value="pixel"' in settings_after
                  and next(item["id"] for item in themes.theme_choices()
                           if item["active"]) == "pixel")

            saved = asyncio.run(main.save_theme_setting(
                _request("/settings/theme", form={"theme": "win2001"})))
            page = main.dashboard(_request("/")).body.decode("utf-8")
            rendered["win2001"] = page
            check("Windows 98 remains selectable and uses the base stylesheet",
                  saved.status_code == 303 and 'data-theme="win2001"' in page
                  and "/static/themes/" not in page)
            check("every theme shows the Minhas Finanças brand title and section",
                  all('class="app-brand"' in body
                      and 'class="brand-name">Minhas Finanças</span>' in body
                      and 'Gerenciador de finanças pessoais</span>' in body
                      and 'class="window-section">Gastos</span>' in body
                      and 'class="brand-mark"' in body
                      for body in rendered.values()))
            fixed_id = db.create_fixed_expense("Aluguel", 100000)
            fixed_page = main.fixed_page(_request(
                "/fixed", query=f"month={date.today().strftime('%Y-%m')}"))
            fixed_body = fixed_page.body.decode("utf-8")
            check("fixed paid state uses a switch with accessible state",
                  'class="tick switch"' in fixed_body
                  and 'role="switch"' in fixed_body
                  and 'aria-checked="false"' in fixed_body
                  and 'class="switch-track"' in fixed_body)
            db.insert_transactions([{
                "occurred_on": date.today().isoformat(), "occurred_time": None,
                "merchant": "Teste switch", "amount_cents": 1234,
                "currency": "BRL", "category": "Other", "bank": "Itaú",
                "is_subscription": False, "subscription_id": None,
                "notes": None, "import_id": None, "raw_line": None,
            }])
            tx_id = db.list_transactions()[0]["id"]
            edit_body = main.edit_transaction_form(
                _request(f"/transactions/{tx_id}/edit"), tx_id).body.decode("utf-8")
            check("subscription flag uses a themed switch input",
                  'class="switch-field"' in edit_body
                  and 'class="switch-input"' in edit_body)
            check("upload-template options use switch inputs",
                  'class="check-label switch-field"' in settings_body
                  and 'class="switch-input"' in settings_body)

            bad = asyncio.run(main.save_theme_setting(
                _request("/settings/theme", form={"theme": "nope"})))
            check("an invalid theme is refused without overwriting",
                  bad.status_code == 303 and "error=" in bad.headers["location"]
                  and db.get_setting(themes.SETTING_KEY) == "win2001")

            static = Path(__file__).resolve().parent.parent / "app" / "static"
            base_css = (static / "style.css").read_text(encoding="utf-8")
            calm_css = (static / "themes" / "calm.css").read_text(encoding="utf-8")
            pixel_css = (static / "themes" / "pixel.css").read_text(encoding="utf-8")
            check("Win98 tokens preserve the classic teal and navy",
                  "--page-bg: #008080" in base_css
                  and "--table-head-bg: #000080" in base_css)
            check("Calm uses the terracotta/sage palette",
                  "#A95332" in calm_css and "#93A192" in calm_css
                  and "#EDE9E4" in calm_css)
            check("Pixel uses paper, hard borders and lime accent",
                  "#F3F0E6" in pixel_css and "#00FF00" in pixel_css)
            check("theme CSS is cache-busted",
                  main.theme_version("calm") != "0"
                  and main.style_version() != "0")
    finally:
        config.DB_PATH, config.UPLOAD_DIR = old_db, old_uploads

    print(f"\nTheme checks: {checks - failures}/{checks} passed")
    return failures


if __name__ == "__main__":
    raise SystemExit(run())
