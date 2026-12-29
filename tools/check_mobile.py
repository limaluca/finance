"""Checks for the read-only mobile PWA snapshot and its Cloudflare Worker.

Temporary SQLite database and fake upload transport: no personal data, no
network. The Worker route checks run through Node 18+ when available.

    tools/check_mobile.py
"""

import glob
import json
import os
import shutil
import subprocess
import sys
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import cloud, config, db, main, mobile, reporting, statement  # noqa: E402


def _node_binary() -> str | None:
    candidates = []
    explicit = os.environ.get("NODE_BIN")
    if explicit:
        candidates.append(explicit)
    found = shutil.which("node")
    if found:
        candidates.append(found)
    candidates.extend(sorted(glob.glob(
        str(Path.home() / ".nvm/versions/node/v*/bin/node")), reverse=True))
    for candidate in candidates:
        try:
            version = subprocess.run(
                [candidate, "-v"], capture_output=True, text=True, timeout=5)
        except (OSError, subprocess.SubprocessError):
            continue
        text = (version.stdout or "").strip().lstrip("v")
        try:
            major = int(text.split(".")[0])
        except ValueError:
            continue
        if version.returncode == 0 and major >= 18:
            return candidate
    return None


def run() -> int:
    checks = 0
    failures = 0

    def check(name: str, condition: bool, detail: str = "") -> None:
        nonlocal checks, failures
        checks += 1
        failures += 0 if condition else 1
        suffix = f" ({detail})" if detail and not condition else ""
        print(f"  {name}: {'ok' if condition else 'FAILED'}{suffix}")

    print("\nMobile snapshot checks (temporary database)")
    old_db = config.DB_PATH
    old_url, old_token = config.WORKER_URL, config.WORKER_TOKEN
    old_limit = mobile.MAX_TRANSACTIONS
    try:
        with tempfile.TemporaryDirectory(prefix="finance-mobile-") as temp:
            config.DB_PATH = Path(temp) / "mobile.db"
            config.WORKER_URL, config.WORKER_TOKEN = "", ""
            db.init_db()
            today = date.today()
            month = today.strftime("%Y-%m")
            statement_month = reporting.statement_month_for(month, today)
            _, period_end = statement.statement_period(statement_month, bank="Itaú")
            earlier = (date.fromisoformat(period_end) - timedelta(days=2)).isoformat()
            db.insert_transactions([
                {
                    "occurred_on": period_end, "occurred_time": None,
                    "merchant": "Mercado Teste", "amount_cents": 5000,
                    "currency": "BRL", "category": "Groceries", "bank": "Itaú",
                    "is_subscription": False, "subscription_id": None,
                    "notes": None, "import_id": None, "raw_line": None,
                },
                {
                    "occurred_on": earlier, "occurred_time": None,
                    "merchant": "Café Açaí", "amount_cents": 1200,
                    "currency": "BRL", "category": "Food & Dining", "bank": "C6",
                    "is_subscription": False, "subscription_id": None,
                    "notes": None, "import_id": None, "raw_line": None,
                },
            ])
            db.create_installment("Plano teste", 10000, 3, month, "Itaú")
            db.create_subscription("Serviço teste", 12900, "Itaú")
            fixed_id = db.create_fixed_expense("Conta teste", 1500, due_day=10)
            db.create_fixed_expense("Luz teste", 7000, due_day=20)
            db.set_fixed_expense_paid(fixed_id, month, True)
            db.create_verba("Férias teste", 20000,
                            (today - timedelta(days=2)).isoformat(),
                            (today + timedelta(days=5)).isoformat())
            db.set_setting(reporting.INCOME_KEY, "123456")
            db.set_setting(reporting.SAVINGS_KEY, "654321")

            fixed_now = datetime(2026, 12, 29, 14, 5)
            html = mobile.render_mobile(
                month=month, today=today, theme="calm", now=fixed_now)
            check("mobile page is a self-contained PWA shell",
                  html.lstrip().startswith("<!DOCTYPE html>")
                  and 'data-theme="calm"' in html
                  and 'name="viewport"' in html
                  and 'rel="manifest"' in html
                  and "mobile.js" not in html  # inline script comes from the file
                  and ".m-tabbar" in html
                  and 'data-tab="resumo"' in html
                  and 'data-tab="gastos"' in html
                  and 'data-tab="parcelas"' in html
                  and 'data-tab="assinaturas"' in html
                  and 'data-tab="fixas"' in html)
            check("mobile page is not the desktop window chrome",
                  'class="window"' not in html and "statusbar" not in html)
            check("mobile summary uses the same monthly numbers",
                  "Mercado Teste" in html
                  and "R$ 50,00" in html
                  and "R$ 100,00" in html
                  and "R$ 129,00" in html
                  and "R$ 85,00" in html
                  and "Café Açaí" in html
                  and "Alimentação" in html
                  and "Supermercado" in html)
            check("mobile page shows installments, subscriptions and fixed bills",
                  "Plano teste" in html and "1 de 3" in html
                  and "Serviço teste" in html and "R$ 1.548,00" in html
                  and "Conta teste" in html and "Luz teste" in html
                  and "Paga" in html and "Pendente" in html)
            check("mobile page shows active Férias and sync freshness",
                  "Férias teste" in html
                  and "sincronizada em 29/12 às 14:05" in html)
            check("mobile search and category chips are wired",
                  'id="tx-search"' in html
                  and 'class="m-chip active"' in html
                  and 'data-category="Groceries"' in html
                  and "applyFilters" in html
                  and "showTab" in html)
            check("income and savings stay off the mobile snapshot",
                  "1.234,56" not in html and "6.543,21" not in html
                  and "income" not in html.lower())
            check("mobile snapshot stays under the Worker upload limit",
                  len(html.encode("utf-8")) < cloud.MOBILE_MAX_BODY,
                  str(len(html.encode("utf-8"))))

            pixel = mobile.render_mobile(month=month, today=today, theme="pixel",
                                         now=fixed_now)
            win = mobile.render_mobile(month=month, today=today, theme="win2001",
                                       now=fixed_now)
            check("mobile page carries the active theme",
                  'data-theme="pixel"' in pixel and 'data-theme="win2001"' in win
                  and "data:font/woff2" in html
                  and "data:font/woff2" not in pixel)

            mobile.MAX_TRANSACTIONS = 1
            truncated = mobile.render_mobile(
                month=month, today=today, theme="calm", now=fixed_now)
            check("mobile snapshot caps the transaction list",
                  "Mostrando os 1 lançamentos mais recentes de 2." in truncated
                  and truncated.count('class="m-tx"') == 1)
            mobile.MAX_TRANSACTIONS = old_limit

            # Upload path --------------------------------------------------
            config.WORKER_URL, config.WORKER_TOKEN = (
                "https://worker.test", "secret")
            seen = {}

            def fake_upload(url, headers, body):
                seen.update(url=url, headers=headers, body=json.loads(body))

            result = cloud.upload_mobile(
                transport=fake_upload, month=month, theme="calm", now=fixed_now)
            check("mobile upload posts to /publish/mobile",
                  seen.get("url") == "https://worker.test/publish/mobile"
                  and result.get("uploaded") is True)
            check("mobile upload carries the bearer token",
                  seen.get("headers", {}).get("Authorization") == "Bearer secret")
            check("mobile upload carries versioned HTML",
                  seen.get("body", {}).get("version") == 2
                  and "<!DOCTYPE html>" in seen.get("body", {}).get("html", "")
                  and "m-tabbar" in seen.get("body", {}).get("html", "")
                  and "2026-12-29T14:05:00" in seen.get("body", {}).get("generated_at", ""))

            config.WORKER_URL, config.WORKER_TOKEN = "", ""
            check("mobile upload is inert without a Worker",
                  cloud.upload_mobile()["uploaded"] is False
                  and cloud.sync_mobile_best_effort()["uploaded"] is False)

            calls = []
            original_sync = cloud.sync_mobile_best_effort
            original_token = config.TELEGRAM_BOT_TOKEN
            original_chat = config.TELEGRAM_CHAT_ID
            cloud.sync_mobile_best_effort = lambda: calls.append(1) or {"uploaded": False}
            config.TELEGRAM_BOT_TOKEN, config.TELEGRAM_CHAT_ID = "", ""
            try:
                main._publish_after_import()
            finally:
                cloud.sync_mobile_best_effort = original_sync
                config.TELEGRAM_BOT_TOKEN = original_token
                config.TELEGRAM_CHAT_ID = original_chat
            check("import hook refreshes the mobile copy without Telegram",
                  len(calls) == 1)
    finally:
        config.DB_PATH = old_db
        config.WORKER_URL, config.WORKER_TOKEN = old_url, old_token
        mobile.MAX_TRANSACTIONS = old_limit

    node = _node_binary()
    if node:
        worker_script = Path(__file__).resolve().parent / "check_worker.mjs"
        result = subprocess.run([node, str(worker_script)],
                                capture_output=True, text=True, timeout=30)
        passed = result.stdout.count(": ok")
        check("Worker auth, login, PWA and publish routes pass",
              result.returncode == 0 and passed >= 18,
              (result.stderr or result.stdout)[-240:])
    else:
        print("  Worker route checks: skipped (Node 18+ not found)")

    print(f"\nMobile checks: {checks - failures}/{checks} passed")
    return failures


if __name__ == "__main__":
    raise SystemExit(run())
