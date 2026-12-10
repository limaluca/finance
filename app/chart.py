"""Windows 98 style summary card, rendered to PNG with Pillow.

The look is deliberate: gray window, navy title bar, beveled panels and chunky
segmented progress bars. It is drawn from primitives rather than an image
template, so the numbers can change without a designer.

`render_summary_png(view)` returns PNG bytes; `caption_for(view)` returns the
short text that travels with the photo.
"""

from datetime import datetime
from io import BytesIO

from PIL import Image, ImageDraw, ImageFont

CANVAS = (1080, 1500)
DESKTOP = (0, 128, 128)
FACE = (192, 192, 192)
WHITE = (255, 255, 255)
GRAY = (128, 128, 128)
DARK = (0, 0, 0)
NAVY = (0, 0, 128)
NAVY_LIGHT = (16, 132, 208)
GREEN = (0, 120, 0)
MAROON = (140, 0, 0)
TROUGH = (255, 255, 255)

MONTHS_SHORT = ("jan", "fev", "mar", "abr", "mai", "jun",
                "jul", "ago", "set", "out", "nov", "dez")
MONTHS_FULL = ("janeiro", "fevereiro", "março", "abril", "maio", "junho",
               "julho", "agosto", "setembro", "outubro", "novembro", "dezembro")

_BOLD = (
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
)
_REGULAR = (
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "/System/Library/Fonts/Helvetica.ttc",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
)
_MONO = (
    "/System/Library/Fonts/Menlo.ttc",
    "/System/Library/Fonts/Monaco.ttf",
    "/System/Library/Fonts/Courier.ttc",
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationMono-Regular.ttf",
)


def _font(candidates: tuple[str, ...], size: int) -> ImageFont.FreeTypeFont:
    for path in candidates:
        try:
            return ImageFont.truetype(path, size, index=0)
        except OSError:
            continue
    # Pillow's built-in bitmap font, scaled. Ugly but never crashes.
    return ImageFont.load_default(size=size)


def _br(value: float) -> str:
    text = f"{value:,.2f}"
    return text.replace(",", "\0").replace(".", ",").replace("\0", ".")


def _money(cents: int) -> str:
    sign = "-" if cents < 0 else ""
    return f"{sign}R$ {_br(abs(cents) / 100)}"


def _compact(cents: int) -> str:
    value = abs(cents) / 100
    if value >= 1000:
        text = f"{value / 1000:,.1f}".replace(".", ",")
        return text + "k"
    return f"{value:,.0f}".replace(",", ".")


def _bevel(draw: ImageDraw.ImageDraw, box: tuple[int, int, int, int],
           raised: bool = True, width: int = 2) -> None:
    x0, y0, x1, y1 = box
    top_left, bottom_right = ((WHITE, GRAY) if raised else (GRAY, WHITE))
    for offset in range(width):
        draw.line([(x0 + offset, y0 + offset), (x1 - offset, y0 + offset)], fill=top_left)
        draw.line([(x0 + offset, y0 + offset), (x0 + offset, y1 - offset)], fill=top_left)
        draw.line([(x1 - offset, y0 + offset), (x1 - offset, y1 - offset)], fill=bottom_right)
        draw.line([(x0 + offset, y1 - offset), (x1 - offset, y1 - offset)], fill=bottom_right)


def _panel(draw: ImageDraw.ImageDraw, box: tuple[int, int, int, int]) -> None:
    draw.rectangle(box, fill=FACE)
    _bevel(draw, box, raised=True, width=2)


def _progress(draw: ImageDraw.ImageDraw, box: tuple[int, int, int, int],
              fraction: float) -> None:
    """Win98 progress: sunken white trough with navy blocks."""
    x0, y0, x1, y1 = box
    draw.rectangle(box, fill=TROUGH)
    _bevel(draw, box, raised=False, width=2)

    inner = (x0 + 4, y0 + 4, x1 - 4, y1 - 4)
    ix0, iy0, ix1, iy1 = inner
    block, gap = 20, 3
    slots = max(1, int((ix1 - ix0 + gap) / (block + gap)))
    filled = int(round(max(0.0, min(1.0, fraction)) * slots))
    if fraction > 0 and filled == 0:
        filled = 1
    for index in range(filled):
        bx = ix0 + index * (block + gap)
        draw.rectangle((bx, iy0, bx + block, iy1), fill=NAVY)


def _title_bar(draw: ImageDraw.ImageDraw, box: tuple[int, int, int, int],
               title: str = "Resumo financeiro") -> None:
    x0, y0, x1, y1 = box
    draw.rectangle(box, fill=NAVY)
    width = max(1, x1 - x0)
    for offset in range(width):
        mix = offset / width
        colour = tuple(round(NAVY[i] + (NAVY_LIGHT[i] - NAVY[i]) * mix) for i in range(3))
        draw.line([(x0 + offset, y0), (x0 + offset, y1)], fill=colour)

    draw.text((x0 + 18, y0 + (y1 - y0) // 2), title,
              font=_font(_BOLD, 30), fill=WHITE, anchor="lm")

    size = 38
    gap = 4
    symbols = ("_", "□", "×")
    for index, symbol in enumerate(reversed(symbols)):
        bx = x1 - 14 - (index + 1) * size - index * gap
        draw.rectangle((bx, y0 + 8, bx + size, y0 + 8 + 30), fill=FACE)
        _bevel(draw, (bx, y0 + 8, bx + size, y0 + 8 + 30), raised=True, width=2)
        draw.text((bx + size / 2, y0 + 22), symbol, font=_font(_BOLD, 20),
                  fill=DARK, anchor="mm")


def _field(draw: ImageDraw.ImageDraw, box: tuple[int, int, int, int],
           text: str, font, fill=DARK, anchor: str = "la") -> None:
    draw.rectangle(box, fill=TROUGH)
    _bevel(draw, box, raised=False, width=2)
    x0, y0, x1, y1 = box
    if anchor == "ra":
        draw.text((x1 - 12, (y0 + y1) / 2), text, font=font, fill=fill, anchor="rm")
    else:
        draw.text((x0 + 10, (y0 + y1) / 2), text, font=font, fill=fill, anchor="lm")


def _section(draw: ImageDraw.ImageDraw, box: tuple[int, int, int, int],
             title: str) -> None:
    _panel(draw, box)
    draw.text((box[0] + 22, box[1] + 24), title, font=_font(_BOLD, 22),
              fill=(64, 64, 64), anchor="lm")


def render_summary_png(view: dict, now: datetime | None = None) -> bytes:
    now = now or datetime.now()
    image = Image.new("RGB", CANVAS, DESKTOP)
    draw = ImageDraw.Draw(image)

    window = (24, 24, CANVAS[0] - 24, CANVAS[1] - 24)
    draw.rectangle(window, fill=FACE)
    _bevel(draw, window, raised=True, width=3)
    try:
        year, number = view["month"].split("-")
        month_label = f"{MONTHS_FULL[int(number) - 1]} de {year}"
    except (ValueError, IndexError, KeyError):
        month_label = view.get("month", "")
    _title_bar(draw, (window[0], window[1], window[2], window[1] + 56),
               f"Resumo financeiro — {month_label}")

    left, right = window[0] + 20, window[2] - 20
    parts = view["components"]
    total = parts["monthly_total"]
    income = view.get("income_cents")
    free = view.get("free_cents")
    savings = view.get("savings_cents")

    # --- income and the month total -------------------------------------
    top = (left, 100, right, 356)
    _section(draw, top, "")
    income_text = _money(income) if income is not None else "não definida"
    draw.text((left + 22, 138), "RENDA MENSAL", font=_font(_BOLD, 20),
              fill=(64, 64, 64), anchor="lm")
    draw.text((right - 22, 140), income_text, font=_font(_MONO, 32),
              fill=DARK, anchor="rm")
    draw.text((left + 22, 190), "TOTAL DO MÊS", font=_font(_BOLD, 20),
              fill=(64, 64, 64), anchor="lm")
    draw.text((right - 22, 192), _money(total), font=_font(_MONO, 32),
              fill=DARK, anchor="rm")

    fraction = (total / income) if income else 0
    _progress(draw, (left + 22, 222, right - 22, 264), fraction)

    if income:
        draw.text((left + 22, 292), f"{round(fraction * 100)}% da renda",
                  font=_font(_BOLD, 24), fill=DARK, anchor="lm")
        free_colour = GREEN if (free or 0) >= 0 else MAROON
        draw.text((right - 22, 292), f"Livre {_money(free or 0)}",
                  font=_font(_MONO, 26), fill=free_colour, anchor="rm")
    else:
        draw.text((left + 22, 292),
                  "Renda não definida - Settings > Overview",
                  font=_font(_BOLD, 22), fill=(64, 64, 64), anchor="lm")

    # --- composition ----------------------------------------------------
    comp = (left, 372, right, 640)
    _section(draw, comp, "COMPOSIÇÃO DO MÊS")
    rows = [
        ("Compras", parts["card_expenses_for_total"]),
        ("Parcelas", parts["installments"]["monthly_cents"]),
        ("Assinaturas", parts["subscriptions"]["monthly_cents"]),
        ("Fixos", parts["fixed"]["monthly_cents"]),
    ]
    rows.sort(key=lambda row: -row[1])
    y = 452
    for label, cents in rows:
        draw.text((left + 26, y), label, font=_font(_BOLD, 24),
                  fill=DARK, anchor="lm")
        share = (cents / total) if total else 0
        _progress(draw, (left + 220, y - 13, right - 238, y + 13), share)
        draw.text((right - 26, y), _money(cents), font=_font(_MONO, 24),
                  fill=DARK, anchor="rm")
        y += 50

    # --- banks with any activity ---------------------------------------
    bills = (left, 656, right, 932)
    _section(draw, bills, "BANCOS ATIVOS · FATURAS E ASSINATURAS")
    cards = [card for card in view["cards"]
             if card["total_cents"] or card.get("subscriptions_cents")]
    highest = max((card["total_cents"] for card in cards), default=0) or 1
    y = 714
    for card in cards[:5]:
        draw.text((left + 26, y), card["bank"], font=_font(_BOLD, 22),
                  fill=DARK, anchor="lm")
        note = [f"{card['count']} ops" if card["count"] else "sem compras"]
        if card.get("subscriptions_cents"):
            note.append(f"assin. {_money(card['subscriptions_cents'])}")
        draw.text((left + 26, y + 20), " · ".join(note),
                  font=_font(_REGULAR, 14), fill=(80, 80, 80), anchor="lm")
        _progress(draw, (left + 300, y - 9, right - 238, y + 9),
                  card["total_cents"] / highest if card["total_cents"] else 0)
        if card["total_cents"]:
            draw.text((right - 26, y), _money(card["total_cents"]),
                      font=_font(_MONO, 22), fill=DARK, anchor="rm")
        else:
            draw.text((right - 26, y), "sem fatura",
                      font=_font(_REGULAR, 16), fill=(80, 80, 80), anchor="rm")
        y += 44
    if len(cards) > 5:
        draw.text((left + 26, y + 4), f"+{len(cards) - 5} outro(s) banco(s)",
                  font=_font(_REGULAR, 14), fill=(80, 80, 80), anchor="lm")
    if not cards:
        draw.text((left + 26, y), "Sem faturas em aberto",
                  font=_font(_REGULAR, 22), fill=(80, 80, 80), anchor="lm")

    # --- next months ----------------------------------------------------
    chart = (left, 948, right, 1290)
    _section(draw, chart, "PRÓXIMOS MESES (PARCELAS)")
    months = view.get("installment_months") or []
    base_y = chart[3] - 92
    top_y = chart[1] + 110
    highest = max((row["cents"] for row in months), default=0) or 1
    slot = (right - left - 52) / 6
    for index, row in enumerate(months[:6]):
        centre = left + 26 + slot * index + slot / 2
        height = int(round((row["cents"] / highest) * (base_y - top_y)))
        bar = (centre - 44, base_y - height, centre + 44, base_y)
        if height > 0:
            draw.rectangle(bar, fill=NAVY)
            _bevel(draw, bar, raised=True, width=1)
        year, number = row["month"].split("-")
        label = MONTHS_SHORT[int(number) - 1]
        draw.text((centre, base_y + 18), label, font=_font(_BOLD, 20),
                  fill=DARK, anchor="mm")
        draw.text((centre, base_y + 42), f"R$ {_compact(row['cents'])}",
                  font=_font(_MONO, 17), fill=(64, 64, 64), anchor="mm")

    # --- savings / status -----------------------------------------------
    if savings is not None:
        badge = (left, 1306, right, 1370)
        _panel(draw, badge)
        draw.text((left + 22, (badge[1] + badge[3]) // 2), "RESERVA",
                  font=_font(_BOLD, 20), fill=(64, 64, 64), anchor="lm")
        draw.text((right - 22, (badge[1] + badge[3]) // 2), _money(savings),
                  font=_font(_MONO, 26), fill=DARK, anchor="rm")

    status = (left, 1400, right, 1456)
    _panel(draw, status)
    days = view.get("days_stale")
    if days is None:
        freshness = "Sem importações salvas"
    elif days == 0:
        freshness = "Atualizado hoje"
    elif days == 1:
        freshness = "Atualizado há 1 dia"
    else:
        freshness = f"Atualizado há {days} dias"
    draw.text((status[0] + 16, (status[1] + status[3]) // 2),
              f"{freshness} · {view.get('transaction_count', 0)} lançamentos",
              font=_font(_REGULAR, 20), fill=DARK, anchor="lm")
    draw.text((status[2] - 16, (status[1] + status[3]) // 2),
              now.strftime("%d/%m/%Y %H:%M"),
              font=_font(_REGULAR, 20), fill=DARK, anchor="rm")

    buffer = BytesIO()
    image.save(buffer, format="PNG", optimize=True)
    return buffer.getvalue()


def caption_for(view: dict, now: datetime | None = None) -> str:
    now = now or datetime.now()
    cards = " · ".join(
        f"{card['bank']} {_money(card['total_cents'])}"
        for card in view["cards"]
        if card["purchases_cents"] or card["installments_cents"])
    total = view["components"]["monthly_total"]
    line = f"💳 <b>Resumo</b> — {now.strftime('%d/%m %H:%M')}"
    if cards:
        line += f"\n{cards}"
    line += f"\nTotal do mês {_money(total)}"
    if view.get("income_cents") is not None:
        line += f" · Livre {_money(view['free_cents'] or 0)}"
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
