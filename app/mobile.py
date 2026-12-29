"""Render a self-contained read-only mobile snapshot of the local database.

The phone never talks to SQLite or to the Mac. `finance mobile publish` (and
the import hook) uploads the rendered HTML to the existing Cloudflare Worker,
which serves it only after the phone logs in. Everything in this module is a
projection of the same domain helpers the desktop pages use.
"""

import base64
from datetime import date, datetime
from pathlib import Path

from jinja2 import Environment, FileSystemLoader

from . import commitments, db, i18n, parsing, reporting, themes

BASE_DIR = Path(__file__).resolve().parent
MOBILE_CSS_PATH = BASE_DIR / "static" / "mobile.css"
MOBILE_JS_PATH = BASE_DIR / "static" / "mobile.js"
INTER_FONT_PATH = BASE_DIR / "static" / "fonts" / "inter-latin.woff2"
MAX_TRANSACTIONS = 300


def _month_title(year_month: str) -> str:
    try:
        value = date.fromisoformat(year_month + "-01")
    except (ValueError, TypeError):
        return year_month or ""
    return f"{i18n.month_name(value.month).capitalize()} de {value.year}"


def _short_month(year_month: str) -> str:
    try:
        return f"{i18n.month_short(int(year_month[5:7]))}/{year_month[2:4]}"
    except (ValueError, TypeError):
        return year_month


def _freshness(view: dict) -> str:
    days = view.get("days_stale")
    if days is None:
        when = "Sem importações salvas"
    elif days == 0:
        when = "Atualizado hoje"
    elif days == 1:
        when = "Atualizado há 1 dia"
    else:
        when = f"Atualizado há {days} dias"
    return f"{when} · {view.get('transaction_count', 0)} lançamentos"


def _environment() -> Environment:
    env = Environment(
        loader=FileSystemLoader(str(BASE_DIR / "templates")),
        autoescape=True,
    )
    env.filters["cat"] = i18n.category_label
    env.globals.update(
        money=parsing.format_cents,
        month_title=_month_title,
    )
    return env


def build_view(month: str | None = None, today: date | None = None,
               now: datetime | None = None) -> dict:
    today = today or date.today()
    now = now or datetime.now()
    month = month or commitments.this_month(today)
    view = reporting.month_view(month, today)

    cards = []
    for card in view["cards"]:
        if not (card["total_cents"] or card.get("subscriptions_cents")):
            continue
        cards.append({
            "bank": card["bank"],
            "total_cents": card["total_cents"],
            "count": card["count"],
            "subscriptions_cents": card.get("subscriptions_cents", 0),
            "period": card.get("period", ""),
        })

    reminders = []
    for row in reporting.bill_reminders(today):
        due_day = row["due"][8:10] + "/" + row["due"][5:7]
        if row["status"] == "overdue":
            status = f"Vencida há {-row['days_left']} dia(s)"
            tone = "danger"
        elif row["status"] == "today":
            status = "Vence hoje"
            tone = "warn"
        else:
            status = f"Em {row['days_left']} dia(s)"
            tone = "muted"
        reminders.append({
            "bank": row["bank"],
            "statement": row["statement"],
            "statement_label": _month_title(row["statement"]),
            "due_label": due_day,
            "total_cents": row["total_cents"],
            "status": status,
            "tone": tone,
        })

    verbas = []
    for row in reporting.verba_cards(today):
        amount = int(row["amount_cents"] or 0)
        spent = int(row["spent_cents"] or 0)
        percent = min(100, max(0, round(spent * 100 / amount))) if amount else 0
        verbas.append({
            "name": row["name"],
            "amount_cents": amount,
            "spent_cents": spent,
            "remaining_cents": int(row["remaining_cents"]),
            "start_date": row["start_date"],
            "end_date": row["end_date"],
            "days_left": row["days_left"],
            "per_day_cents": row["per_day_cents"],
            "over": bool(row["over"]),
            "percent": percent,
        })

    months = []
    raw_months = view.get("installment_months") or []
    highest = max((row["cents"] for row in raw_months), default=0) or 1
    for row in raw_months:
        months.append({
            "month": row["month"],
            "label": _short_month(row["month"]),
            "cents": row["cents"],
            "pending_cents": row.get("pending_cents", 0),
            "width": round(row["cents"] * 100 / highest) if highest else 0,
        })

    all_rows = db.list_transactions()
    total_transactions = len(all_rows)
    shown_rows = all_rows[:MAX_TRANSACTIONS]
    verba_names = {int(row["id"]): row["name"] for row in db.list_verbas()}
    transactions = []
    category_labels: dict[str, str] = {}
    for row in shown_rows:
        category = row["category"]
        category_label = i18n.category_label(category)
        category_labels[category] = category_label
        verba_name = verba_names.get(int(row["verba_id"])) if row["verba_id"] else ""
        search_text = " ".join(part for part in (
            row["merchant"], category_label, row["bank"], verba_name or "",
        ) if part).casefold()
        transactions.append({
            "date": row["occurred_on"],
            "day": row["occurred_on"][8:10],
            "month_short": i18n.month_short(int(row["occurred_on"][5:7])),
            "merchant": row["merchant"],
            "amount_cents": row["amount_cents"],
            "amount_text": parsing.format_cents(row["amount_cents"], row["currency"]),
            "category": category,
            "category_label": category_label,
            "bank": row["bank"],
            "is_subscription": bool(row["is_subscription"]),
            "is_installment": bool(row["installment_id"]),
            "verba_name": verba_name,
            "search_text": search_text,
        })
    categories = [
        {"key": key, "label": category_labels[key]}
        for key in sorted(category_labels, key=lambda key: category_labels[key].casefold())
    ]

    installment_rows = db.list_installments()
    installment_totals = commitments.installment_totals(installment_rows, month)
    plans = []
    for plan in commitments.plans(installment_rows, month):
        if plan.finished:
            continue
        plans.append({
            "description": plan.description,
            "bank": plan.bank,
            "monthly_text": parsing.format_cents(plan.monthly_cents, plan.currency),
            "number": plan.number,
            "total": plan.total,
            "percent_paid": plan.percent_paid,
            "upcoming": plan.upcoming,
            "first_label": _month_title(plan.first_month),
            "last_label": _month_title(plan.last_month),
            "remaining_text": parsing.format_cents(plan.remaining_cents, plan.currency),
        })

    subscription_rows = db.list_subscriptions()
    subscriptions = []
    for row in subscription_rows:
        monthly = int(row["monthly_cents"])
        subscriptions.append({
            "description": row["description"],
            "bank": row["bank"],
            "monthly_cents": monthly,
            "annual_cents": monthly * 12,
        })

    fixed_rows = db.list_fixed_expenses(month)
    fixed_expenses = []
    for row in fixed_rows:
        fixed_expenses.append({
            "description": row["description"],
            "monthly_cents": int(row["monthly_cents"]),
            "due_day": row["due_day"],
            "paid": bool(row["paid"]),
        })

    return {
        "month": month,
        "month_label": _month_title(month),
        "statement_month": view["statement_month"],
        "statement_month_label": _month_title(view["statement_month"]),
        "freshness": _freshness(view),
        "sync_label": now.strftime("%d/%m às %H:%M"),
        "components": view["components"],
        "cards": cards,
        "reminders": reminders,
        "verbas": verbas,
        "months": months,
        "transactions": transactions,
        "transaction_count": total_transactions,
        "transactions_truncated": total_transactions > len(shown_rows),
        "categories": categories,
        "installments_summary": installment_totals,
        "plans": plans,
        "subscriptions_summary": commitments.subscription_totals(subscription_rows),
        "subscriptions": subscriptions,
        "fixed_summary": commitments.fixed_totals(fixed_rows),
        "fixed_expenses": fixed_expenses,
    }


def render_mobile(month: str | None = None, today: date | None = None,
                  theme: str | None = None, now: datetime | None = None) -> str:
    context = build_view(month=month, today=today, now=now)
    context["app_theme"] = theme or themes.current_theme()
    context["mobile_css"] = MOBILE_CSS_PATH.read_text(encoding="utf-8")
    context["mobile_js"] = MOBILE_JS_PATH.read_text(encoding="utf-8")
    if context["app_theme"] == "calm" and INTER_FONT_PATH.exists():
        context["inter_font_data"] = base64.b64encode(
            INTER_FONT_PATH.read_bytes()).decode("ascii")
    else:
        context["inter_font_data"] = ""
    return _environment().get_template("mobile.html").render(**context)
