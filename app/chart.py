"""The Telegram summary card: style dispatch and the caption.

Rendering lives in `app/cardstyles.py`, which has five deliberately different
looks over the same numbers. This module picks the active one and builds the
short caption that travels with the photo.

Income is never printed, by design: the card only shows what share of it the
month commits ("59% comprometido").
"""

from datetime import datetime

from . import cardstyles

DEFAULT_STYLE = "win98"


def render_summary_png(view: dict, style: str | None = None,
                       now: datetime | None = None) -> bytes:
    from . import config

    return cardstyles.render(view, style or config.CARD_STYLE or DEFAULT_STYLE, now)


def money(cents: int) -> str:
    return cardstyles._money(cents)


def caption_for(view: dict, now: datetime | None = None) -> str:
    now = now or datetime.now()
    cards = [card for card in view["cards"]
             if card["total_cents"] or card.get("subscriptions_cents")]
    parts = [f"{card['bank']} {money(card['total_cents'])}" for card in cards[:3]
             if card["total_cents"]]
    if len(cards) > 3:
        parts.append(f"+{len(cards) - 3} bancos")
    total = view["components"]["monthly_total"]

    line = f"💳 <b>Resumo</b> — {now.strftime('%d/%m %H:%M')}"
    if parts:
        line += "\n" + " · ".join(parts)
    line += f"\nTotal do mês {money(total)}"
    percent = cardstyles._pct(view)
    if percent is not None:
        line += f" · {percent}% comprometido"

    days = view.get("days_stale")
    if days is None:
        line += "\nSem importações salvas"
    elif days == 0:
        line += "\nAtualizado hoje"
    elif days == 1:
        line += "\nAtualizado há 1 dia"
    else:
        line += f"\nAtualizado há {days} dias"
    return line
