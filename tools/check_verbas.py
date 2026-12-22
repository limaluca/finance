"""Checks for verbas (allowances): cap, period, assignment, routes and card.

Temporary database only; never touches the personal one. Run with
`tools/check_verbas.py` (also part of `finance check`).
"""

import asyncio
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import urlencode

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from starlette.requests import Request  # noqa: E402

from app import config, db, main, reporting  # noqa: E402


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


def _tx(bank, occurred_on, merchant, cents):
    return {"occurred_on": occurred_on, "occurred_time": None, "merchant": merchant,
            "amount_cents": cents, "currency": "BRL", "category": "Other",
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

    print("\nFérias checks (temporary database)")
    old_db, old_uploads = config.DB_PATH, config.UPLOAD_DIR
    try:
        with tempfile.TemporaryDirectory(prefix="finance-verbas-") as temp:
            config.DB_PATH = Path(temp) / "verbas.db"
            config.UPLOAD_DIR = Path(temp) / "uploads"
            config.UPLOAD_DIR.mkdir()
            db.init_db()

            today = date.today()
            start = (today - timedelta(days=2)).isoformat()
            end = (today + timedelta(days=5)).isoformat()
            before = (today - timedelta(days=20)).isoformat()
            inside = (today - timedelta(days=1)).isoformat()
            inside2 = today.isoformat()

            db.insert_transactions([
                _tx("Itaú", inside, "Hotel", 10000),
                _tx("Itaú", inside2, "Restaurante", 2000),
                _tx("Itaú", before, "Mercado", 3000),
                _tx("Itaú", inside, "Estorno hotel", -1500),
            ])
            txs = {row["merchant"]: row["id"] for row in db.list_transactions()}

            verba_id = db.create_verba("Férias", 50000, start, end)
            verba = db.get_verba(verba_id)
            check("creating a verba starts with nothing spent",
                  verba["amount_cents"] == 50000 and verba["spent_cents"] == 0)

            suggestions = {row["merchant"] for row in db.verba_suggestions(verba_id)}
            check("suggestions include unassigned rows inside the dates",
                  suggestions == {"Hotel", "Restaurante", "Estorno hotel"}, str(suggestions))
            check("suggestions exclude rows outside the dates",
                  "Mercado" not in suggestions)
            check("refunds inside the period are suggested too",
                  "Estorno hotel" in suggestions)

            changed = db.assign_to_verba(verba_id, [txs["Hotel"], txs["Restaurante"]])
            check("bulk assignment counts the rows", changed == 2)
            check("spent adds the assigned rows",
                  db.get_verba(verba_id)["spent_cents"] == 12000)
            check("assigned rows leave the suggestions",
                  all(row["verba_id"] == verba_id for row in db.verba_transactions(verba_id))
                  and "Hotel" not in {r["merchant"] for r in db.verba_suggestions(verba_id)})

            rows = db.list_transactions(verba_id=verba_id)
            check("list_transactions filters by verba",
                  {r["merchant"] for r in rows} == {"Hotel", "Restaurante"},
                  str([r["merchant"] for r in rows]))
            filtered = main.dashboard(_request("/", query=f"ferias={verba_id}"))
            filtered_body = filtered.body.decode("utf-8")
            check("Spending filter by Férias shows only assigned purchases",
                  "Hotel" in filtered_body and "Mercado" not in filtered_body)
            full_body = main.dashboard(_request("/")).body.decode("utf-8")
            check("assigned purchases carry a Férias badge in the list",
                  "férias: Férias" in full_body)

            db.assign_to_verba(verba_id, [txs["Estorno hotel"]])
            check("a refund assigned to the verba reduces the spent amount",
                  db.get_verba(verba_id)["spent_cents"] == 10500)
            bill_body = main.dashboard(_request("/")).body.decode("utf-8")
            check("Spending totals the Férias rows on a bill that has them",
                  "Férias nesta fatura:" in bill_body
                  and "R$ 105,00" in bill_body
                  and "3 lançamento(s) marcado(s)" in bill_body)
            empty_body = main.dashboard(_request(
                "/", query="statement=2026-12")).body.decode("utf-8")
            check("Spending hides the Férias total when the bill has none",
                  "Férias nesta fatura:" not in empty_body)

            other_id = db.create_verba("Casa", 30000, start, end)
            other_suggestions = {r["merchant"] for r in db.verba_suggestions(other_id)}
            check("rows already in another verba are not suggested",
                  other_suggestions == set(), str(other_suggestions))
            db.assign_to_verba(other_id, [txs["Hotel"]])
            check("moving a row to another verba updates both totals",
                  db.get_verba(verba_id)["spent_cents"] == 500
                  and db.get_verba(other_id)["spent_cents"] == 10000)

            db.update_transaction(txs["Hotel"], verba_id=None)
            check("clearing verba_id on a transaction unassigns it",
                  db.get_verba(other_id)["spent_cents"] == 0)

            db.assign_to_verba(other_id, [txs["Hotel"]])
            db.delete_verba(other_id)
            hotel = db.get_transaction(txs["Hotel"])
            check("deleting a verba keeps the transactions, unassigned",
                  hotel is not None and hotel["verba_id"] is None)

            cards = reporting.verba_cards(today)
            check("an active verba shows on the card",
                  len(cards) == 1 and cards[0]["name"] == "Férias"
                  and cards[0]["remaining_cents"] == 49500, str(cards))
            check("the card shows a safe daily amount",
                  cards[0]["per_day_cents"] == 49500 // 6, str(cards[0]))
            check("a verba outside its dates is not on the card",
                  reporting.verba_cards(date.fromisoformat(before)) == [])

            # --- routes -------------------------------------------------
            page = main.verbas_page(_request("/ferias"))
            body = page.body.decode("utf-8")
            check("the ferias page renders", page.status_code == 200
                  and "Férias" in body and "Sugestões no período" in body)

            created = asyncio.run(main.create_verba(_request("/ferias", form={
                "name": "Natal", "amount": "300,00",
                "start_date": today.isoformat(), "end_date": end})))
            natal = next((v for v in db.list_verbas() if v["name"] == "Natal"), None)
            check("creating a verba through the form works",
                  created.status_code == 303 and natal is not None
                  and natal["amount_cents"] == 30000)

            bad = asyncio.run(main.create_verba(_request("/ferias", form={
                "name": "Errada", "amount": "100,00",
                "start_date": end, "end_date": start})))
            check("an end date before the start is refused",
                  "error=" in bad.headers.get("location", ""))

            assigned = asyncio.run(main.assign_verba(
                _request(f"/ferias/{natal['id']}/assign",
                         form={"tx_ids": [str(txs["Mercado"])]}), natal["id"]))
            check("assigning from the page works",
                  assigned.status_code == 303
                  and db.get_verba(natal["id"])["spent_cents"] == 3000)

            removed = asyncio.run(main.remove_from_verba(
                _request("/ferias/remove", form={"tx_id": str(txs["Mercado"])})))
            check("removing a row from the page works",
                  removed.status_code == 303
                  and db.get_verba(natal["id"])["spent_cents"] == 0)

            asyncio.run(main.edit_verba(
                _request(f"/ferias/{natal['id']}/edit", form={
                    "name": "Natal 2026", "amount": "450,00",
                    "start_date": today.isoformat(), "end_date": end}), natal["id"]))
            check("editing a verba works",
                  db.get_verba(natal["id"])["amount_cents"] == 45000)

            edited = main.edit_transaction_form(_request("/transactions/1/edit"), 1)
            check("transaction edit page offers the verba picker",
                  'name="verba_id"' in edited.body.decode("utf-8"))

            summary = main.summary_page(_request(
                "/summary", query=f"month={today.strftime('%Y-%m')}"))
            summary_body = summary.body.decode("utf-8")
            check("Summary shows the ferias card",
                  summary_body.count("Férias") >= 1 and "Férias" in summary_body
                  and "Gerenciar férias" in summary_body)
            spending = main.dashboard(_request("/"))
            check("Spending shows the ferias card",
                  "Férias" in spending.body.decode("utf-8")
                  and "Gerenciar férias" in spending.body.decode("utf-8"))
            old = main.old_verbas_redirect()
            check("the old /verbas link redirects to /ferias",
                  old.status_code == 303 and old.headers["location"] == "/ferias")

            # --- scanning an ended holiday -----------------------------
            past_start = (today - timedelta(days=20)).isoformat()
            past_end = (today - timedelta(days=15)).isoformat()
            ended_id = db.create_verba("Férias antigas", 20000, past_start, past_end)
            db.insert_transactions([
                _tx("Itaú", (today - timedelta(days=17)).isoformat(),
                    "Hotel antigo", 5000),
                {**_tx("Itaú", (today - timedelta(days=16)).isoformat(),
                       "Assinatura antiga", 2000),
                 "is_subscription": True, "category": "Subscriptions"},
            ])
            ended_page = main.verbas_page(_request("/ferias")).body.decode("utf-8")
            check("ended holiday has an Escanear button",
                  "Escanear gastos do período" in ended_page)
            check("ended holiday hides suggestions until scanned",
                  "Hotel antigo" not in ended_page)
            scanned = main.verbas_page(_request(
                "/ferias", query=f"scan={ended_id}")).body.decode("utf-8")
            check("scanning an ended holiday lists its expenses",
                  "Hotel antigo" in scanned and "Assinatura antiga" in scanned)
            check("subscriptions in the scan carry a badge",
                  '<span class="badge">assinatura</span>' in scanned)
            check("the scan can tick and untick all expenses",
                  "Marcar todos" in scanned and "Desmarcar todos" in scanned
                  and "feriaTick(" in scanned)
            check("the scan bulk-selection script is actually rendered",
                  "<script>" in scanned and "function feriaTick(" in scanned
                  and "function feriaCount(" in scanned)
            check("the scan shows a footer summing only the ticked expenses",
                  "Total dos marcados" in scanned
                  and 'id="feria-total-' in scanned
                  and 'data-amount="5000"' in scanned
                  and "function feriaMoney(" in scanned)
            db.assign_to_verba(ended_id, [
                row["id"] for row in db.verba_suggestions(ended_id)
                if row["merchant"] == "Hotel antigo"])
            db.delete_verba(ended_id)

            deleted = main.remove_verba(natal["id"])
            check("deleting ferias through the page works",
                  deleted.status_code == 303 and db.get_verba(natal["id"]) is None)
    finally:
        config.DB_PATH, config.UPLOAD_DIR = old_db, old_uploads

    print(f"\nFérias checks: {checks - failures}/{checks} passed")
    return failures


if __name__ == "__main__":
    raise SystemExit(run())
