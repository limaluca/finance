"""Renders the monthly summary as a compact Telegram message.

The numbers come from `app.reporting.month_view`, the same source the Summary
page uses, so the message cannot drift from the app. Formatting is plain text
inside one `<pre>` block per group: a monospaced block keeps the columns lined
up on a phone, where a proportional font would scatter them.
"""

import html
import re
from datetime import datetime

from . import reporting

MONTHS = ("janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho",
          "agosto", "setembro", "outubro", "novembro", "dezembro")


def _br(value: float) -> str:
    """1234.5 -> '1.234,50'."""
    text = f"{value:,.2f}"
    return text.replace(",", "\0").replace(".", ",").replace("\0", ".")


def money(cents: int) -> str:
    sign = "-" if cents < 0 else ""
    return f"{sign}R$ {_br(abs(cents) / 100)}"


def _amount(cents: int, width: int = 10) -> str:
    """Right-aligned number for the monospaced blocks."""
    sign = "-" if cents < 0 else ""
    return f"R$ {sign}{_br(abs(cents) / 100):>{width - 3}}"


def _row(label: str, cents: int, label_width: int = 13) -> str:
    return f"{label:<{label_width}}{_amount(cents)}"


def _month_label(month: str) -> str:
    try:
        year, number = month.split("-")
        return f"{MONTHS[int(number) - 1]} de {year}"
    except (ValueError, IndexError):
        return month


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


def render_text(view: dict, now: datetime | None = None) -> str:
    stamp = (now or datetime.now()).strftime("%d/%m %H:%M")
    lines = [f"💳 <b>Resumo financeiro</b> · {stamp}"]

    for card in view["cards"]:
        if not (card["purchases_cents"] or card["installments_cents"]):
            continue
        lines.append("")
        lines.append(f"<b>{html.escape(card['bank'])}</b> · fatura em aberto")
        lines.append(f"<i>{html.escape(card['period'])}</i>")
        lines.append("<pre>" + "\n".join((
            _row("Compras", card["purchases_cents"]),
            _row("Parcelas", card["installments_cents"]),
            _row("Total", card["total_cents"]),
        )) + "</pre>")

    parts = view["components"]
    installments = parts["installments"]["monthly_cents"]
    subscriptions = parts["subscriptions"]["monthly_cents"]
    fixed = parts["fixed"]["monthly_cents"]
    if installments or subscriptions or fixed:
        lines.append("")
        lines.append(f"<b>Comprometido em {_month_label(view['month'])}</b>")
        lines.append("<pre>" + "\n".join((
            _row("Parcelas", installments),
            _row("Assinaturas", subscriptions),
            _row("Fixos", fixed),
            _row("Total do mês", parts["monthly_total"]),
        )) + "</pre>")

    next_cents = view.get("next_month_installments_cents", 0)
    if next_cents:
        next_month = view.get("next_month_installments_month", "")
        label = f"Parcelas em {_month_label(next_month)}" if next_month else "Parcelas no próximo mês"
        lines.append("")
        lines.append(f"{label}: <b>{money(next_cents)}</b>")

    categories = view.get("top_categories") or []
    if categories:
        listing = " · ".join(
            f"{html.escape(row['category'])} {money(row['total_cents'])}"
            for row in categories)
        lines.append("")
        lines.append(f"<b>Top categorias:</b> {listing}")

    lines.append("")
    lines.append(_freshness(view))
    return "\n".join(lines)


def to_plain(text: str) -> str:
    """Strip the Telegram markup so `--dry-run` reads cleanly in a terminal."""
    without_tags = re.sub(r"</?(?:b|i|pre)>", "", text)
    return html.unescape(without_tags)


def build_view(month: str | None = None, today=None) -> dict:
    """Convenience wrapper that also carries the next month's label."""
    view = reporting.month_view(month, today)
    from . import db

    view["next_month_installments_month"] = db.shift_month(view["month"], 1)
    return view
