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
    """The plain-text summary: aligned blocks, no image, no income value."""
    from . import cardstyles

    stamp = (now or datetime.now()).strftime("%d/%m %H:%M")
    parts = view["components"]
    total = parts["monthly_total"]
    pct = cardstyles._pct(view)
    pending = view.get("installments_pending_cents", 0)

    def amount(cents: int) -> str:
        return cardstyles._amount(cents)

    blocks = [f"💳 <b>RESUMO</b> — {cardstyles._month_label(view).upper()} · {stamp}"]

    summary = [
        f"{'TOTAL DO MES':<16}{amount(total)}",
        f"{'COMPROMETIDO':<16}{str(pct) + '%' if pct is not None else '—'}",
        f"{'AINDA A PAGAR':<16}{amount(pending)}",
    ]
    blocks.append("<pre>" + "\n".join(summary) + "</pre>")

    cards = cardstyles._banks(view)
    if cards:
        body = ["BANCOS"]
        for card in cards:
            value = amount(card["total_cents"]) if card["total_cents"] else "SEM FATURA"
            line = f"{card['bank'].upper():<14}{value}"
            if card["count"]:
                line += f"  {card['count']} OPS"
            body.append(line)
        blocks.append("<pre>" + "\n".join(body) + "</pre>")

    composition = ["COMPOSICAO"]
    for label, cents in cardstyles._composition(view):
        share = (cents / total) if total else 0
        composition.append(
            f"{label.upper():<12}{cardstyles._bar_text(share, 12)}  {amount(cents)}")
    blocks.append("<pre>" + "\n".join(composition) + "</pre>")

    months = view.get("installment_months") or []
    if months:
        highest = max((row["cents"] for row in months), default=0) or 1
        body = ["PROXIMOS MESES"]
        for row in months[:6]:
            name = cardstyles.MONTHS_SHORT[int(row["month"][5:]) - 1].upper()
            body.append(
                f"{name:<4}{cardstyles._bar_text(row['cents'] / highest, 14)}  "
                f"{amount(row['cents'])}  RESTA {amount(row.get('pending_cents', 0))}")
        blocks.append("<pre>" + "\n".join(body) + "</pre>")

    blocks.append(cardstyles._freshness(view))
    return "\n\n".join(blocks)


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
