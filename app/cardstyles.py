"""Card styles for the Telegram summary.

Five deliberately different looks over the same numbers. Income is never
printed: only the share of the month it covers ("59% comprometido"), because
the amount is private and adds little.

`render(view, style)` returns PNG bytes. `chart.py` dispatches here and keeps
the caption, so publishing code does not care which style is active.
"""

import hashlib
from datetime import datetime
from io import BytesIO

from PIL import Image, ImageDraw, ImageFont

CANVAS = (1080, 1440)
STYLES = ("win98", "terminal", "editorial", "dashboard", "receipt")

MONTHS_SHORT = ("jan", "fev", "mar", "abr", "mai", "jun",
                "jul", "ago", "set", "out", "nov", "dez")
MONTHS_FULL = ("janeiro", "fevereiro", "março", "abril", "maio", "junho",
               "julho", "agosto", "setembro", "outubro", "novembro", "dezembro")

_FONTS = {
    "bold": (
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    ),
    "regular": (
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/System/Library/Fonts/Helvetica.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    ),
    "mono": (
        "/System/Library/Fonts/Menlo.ttc",
        "/System/Library/Fonts/Monaco.ttf",
        "/System/Library/Fonts/Courier.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationMono-Regular.ttf",
    ),
    "serif": (
        "/System/Library/Fonts/Supplemental/Georgia.ttf",
        "/System/Library/Fonts/Supplemental/Times New Roman.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSerif-Regular.ttf",
    ),
}


def _font(family: str, size: int) -> ImageFont.FreeTypeFont:
    for path in _FONTS.get(family, _FONTS["regular"]):
        try:
            return ImageFont.truetype(path, size, index=0)
        except OSError:
            continue
    return ImageFont.load_default(size=size)


def _br(value: float) -> str:
    text = f"{value:,.2f}"
    return text.replace(",", "\0").replace(".", ",").replace("\0", ".")


def _money(cents: int) -> str:
    sign = "-" if cents < 0 else ""
    return f"{sign}R$ {_br(abs(cents) / 100)}"


def _amount(cents: int, width: int = 10) -> str:
    """Right-aligned amount for the monospaced text and card blocks."""
    sign = "-" if cents < 0 else ""
    return f"R$ {sign}{_br(abs(cents) / 100):>{width - 3}}"


def _compact(cents: int) -> str:
    value = abs(cents) / 100
    if value >= 1000:
        return f"{value / 1000:,.1f}".replace(".", ",") + "k"
    return f"{value:,.0f}".replace(",", ".")


def _month_label(view: dict) -> str:
    try:
        year, number = view["month"].split("-")
        return f"{MONTHS_FULL[int(number) - 1]} de {year}"
    except (ValueError, IndexError, KeyError):
        return view.get("month", "")


def _pct(view: dict) -> int | None:
    income = view.get("income_cents")
    if not income:
        return None
    return round(view["components"]["monthly_total"] * 100 / income)


def _composition(view: dict) -> list[tuple[str, int]]:
    parts = view["components"]
    rows = [
        ("Compras", parts["card_expenses_for_total"]),
        ("Parcelas", parts["installments"]["monthly_cents"]),
        ("Assinaturas", parts["subscriptions"]["monthly_cents"]),
        ("Fixos", parts["fixed"]["monthly_cents"]),
    ]
    rows.sort(key=lambda row: -row[1])
    return rows


def _banks(view: dict) -> list[dict]:
    return [card for card in view["cards"]
            if card["total_cents"] or card.get("subscriptions_cents")]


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


def _bar_text(fraction: float, width: int = 18) -> str:
    filled = int(round(max(0.0, min(1.0, fraction)) * width))
    if fraction > 0 and filled == 0:
        filled = 1
    return "█" * filled + "░" * (width - filled)


def _png(image: Image.Image) -> bytes:
    buffer = BytesIO()
    image.save(buffer, format="PNG", optimize=True)
    return buffer.getvalue()


# --------------------------------------------------------------------------
# 1. Windows 98
# --------------------------------------------------------------------------


FACE = (192, 192, 192)
WHITE = (255, 255, 255)
GRAY = (128, 128, 128)
DARK = (0, 0, 0)
NAVY = (0, 0, 128)
NAVY_LIGHT = (16, 132, 208)
GREEN = (0, 120, 0)
MAROON = (140, 0, 0)
TROUGH = (255, 255, 255)


def _bevel(draw: ImageDraw.ImageDraw, box, raised: bool = True, width: int = 2) -> None:
    x0, y0, x1, y1 = box
    top_left, bottom_right = ((WHITE, GRAY) if raised else (GRAY, WHITE))
    for offset in range(width):
        draw.line([(x0 + offset, y0 + offset), (x1 - offset, y0 + offset)], fill=top_left)
        draw.line([(x0 + offset, y0 + offset), (x0 + offset, y1 - offset)], fill=top_left)
        draw.line([(x1 - offset, y0 + offset), (x1 - offset, y1 - offset)], fill=bottom_right)
        draw.line([(x0 + offset, y1 - offset), (x1 - offset, y1 - offset)], fill=bottom_right)


def _panel(draw, box, fill=FACE) -> None:
    draw.rectangle(box, fill=fill)
    _bevel(draw, box, raised=True, width=2)


def _section(draw, box, title: str) -> None:
    _panel(draw, box)
    draw.text((box[0] + 22, box[1] + 24), title, font=_font("bold", 21),
              fill=(64, 64, 64), anchor="lm")


def _blocks(draw, box, fraction: float) -> None:
    x0, y0, x1, y1 = box
    draw.rectangle(box, fill=TROUGH)
    _bevel(draw, box, raised=False, width=2)
    ix0, iy0, ix1, iy1 = (x0 + 4, y0 + 4, x1 - 4, y1 - 4)
    block, gap = 20, 3
    slots = max(1, int((ix1 - ix0 + gap) / (block + gap)))
    filled = int(round(max(0.0, min(1.0, fraction)) * slots))
    if fraction > 0 and filled == 0:
        filled = 1
    for index in range(filled):
        bx = ix0 + index * (block + gap)
        draw.rectangle((bx, iy0, bx + block, iy1), fill=NAVY)


def render_win98(view: dict, now: datetime) -> bytes:
    image = Image.new("RGB", CANVAS, (0, 128, 128))
    draw = ImageDraw.Draw(image)
    window = (24, 24, CANVAS[0] - 24, CANVAS[1] - 24)
    draw.rectangle(window, fill=FACE)
    _bevel(draw, window, raised=True, width=3)

    title = (window[0], window[1], window[2], window[1] + 54)
    draw.rectangle(title, fill=NAVY)
    for offset in range(title[2] - title[0]):
        mix = offset / (title[2] - title[0])
        colour = tuple(round(NAVY[i] + (NAVY_LIGHT[i] - NAVY[i]) * mix) for i in range(3))
        draw.line([(title[0] + offset, title[1]), (title[0] + offset, title[3])], fill=colour)
    draw.text((title[0] + 18, title[1] + 27),
              f"Resumo financeiro — {_month_label(view)}",
              font=_font("bold", 29), fill=WHITE, anchor="lm")
    for index, symbol in enumerate(("×", "□", "_")):
        bx = title[2] - 14 - (index + 1) * 38 - index * 4
        draw.rectangle((bx, title[1] + 8, bx + 34, title[1] + 38), fill=FACE)
        _bevel(draw, (bx, title[1] + 8, bx + 34, title[1] + 38), raised=True, width=2)
        draw.text((bx + 17, title[1] + 23), symbol, font=_font("bold", 18),
                  fill=DARK, anchor="mm")

    left, right = window[0] + 20, window[2] - 20
    parts = view["components"]
    total = parts["monthly_total"]
    pct = _pct(view)

    top = (left, 96, right, 330)
    _section(draw, top, "TOTAL DO MÊS")
    draw.text((right - 26, 140), _money(total), font=_font("mono", 40),
              fill=DARK, anchor="rm")
    draw.text((left + 26, 190), "COMPROMETIDO DA RENDA", font=_font("bold", 18),
              fill=(64, 64, 64), anchor="lm")
    draw.text((right - 26, 190), f"{pct}%" if pct is not None else "—",
              font=_font("mono", 26), fill=DARK, anchor="rm")
    _blocks(draw, (left + 26, 214, right - 26, 256), (pct or 0) / 100)
    note = ("Renda não definida em Configurações" if pct is None
            else "valor da renda não é exibido")
    draw.text((left + 26, 286), note, font=_font("regular", 17),
              fill=(80, 80, 80), anchor="lm")

    comp = (left, 346, right, 610)
    _section(draw, comp, "COMPOSIÇÃO DO MÊS")
    y = 424
    for label, cents in _composition(view):
        draw.text((left + 26, y), label, font=_font("bold", 23), fill=DARK, anchor="lm")
        share = (cents / total) if total else 0
        _blocks(draw, (left + 220, y - 12, right - 238, y + 12), share)
        draw.text((right - 26, y), _money(cents), font=_font("mono", 23),
                  fill=DARK, anchor="rm")
        y += 46

    bills = (left, 626, right, 902)
    _section(draw, bills, "BANCOS ATIVOS · FATURAS E ASSINATURAS")
    cards = _banks(view)
    highest = max((card["total_cents"] for card in cards), default=0) or 1
    y = 682
    for card in cards[:5]:
        draw.text((left + 26, y), card["bank"], font=_font("bold", 21), fill=DARK, anchor="lm")
        note = [f"{card['count']} ops" if card["count"] else "sem compras"]
        if card.get("subscriptions_cents"):
            note.append(f"assin. {_money(card['subscriptions_cents'])}")
        draw.text((left + 26, y + 19), " · ".join(note), font=_font("regular", 14),
                  fill=(80, 80, 80), anchor="lm")
        _blocks(draw, (left + 300, y - 8, right - 238, y + 8),
                card["total_cents"] / highest if card["total_cents"] else 0)
        if card["total_cents"]:
            draw.text((right - 26, y), _money(card["total_cents"]),
                      font=_font("mono", 21), fill=DARK, anchor="rm")
        else:
            draw.text((right - 26, y), "sem fatura", font=_font("regular", 16),
                      fill=(80, 80, 80), anchor="rm")
        y += 42

    chart = (left, 918, right, 1252)
    _section(draw, chart, "PRÓXIMOS MESES (PARCELAS)")
    months = view.get("installment_months") or []
    base_y, top_y = chart[3] - 88, chart[1] + 106
    highest = max((row["cents"] for row in months), default=0) or 1
    slot = (right - left - 52) / 6
    for index, row in enumerate(months[:6]):
        centre = left + 26 + slot * index + slot / 2
        height = int(round((row["cents"] / highest) * (base_y - top_y)))
        bar = (centre - 42, base_y - height, centre + 42, base_y)
        if height > 0:
            draw.rectangle(bar, fill=NAVY)
            _bevel(draw, bar, raised=True, width=1)
        draw.text((centre, base_y + 16), MONTHS_SHORT[int(row["month"][5:]) - 1],
                  font=_font("bold", 19), fill=DARK, anchor="mm")
        draw.text((centre, base_y + 40), f"R$ {_compact(row['cents'])}",
                  font=_font("mono", 16), fill=(64, 64, 64), anchor="mm")

    status = (left, 1330, right, 1386)
    _panel(draw, status)
    draw.text((status[0] + 16, (status[1] + status[3]) // 2), _freshness(view),
              font=_font("regular", 19), fill=DARK, anchor="lm")
    draw.text((status[2] - 16, (status[1] + status[3]) // 2),
              now.strftime("%d/%m/%Y %H:%M"), font=_font("regular", 19),
              fill=DARK, anchor="rm")
    return _png(image)


# --------------------------------------------------------------------------
# 2. Terminal
# --------------------------------------------------------------------------


def render_terminal(view: dict, now: datetime) -> bytes:
    background = (7, 12, 8)
    green = (60, 235, 110)
    dim = (40, 150, 70)
    amber = (240, 190, 80)
    image = Image.new("RGB", CANVAS, background)
    draw = ImageDraw.Draw(image)
    mono = lambda size: _font("mono", size)
    left, right = 54, CANVAS[0] - 54
    parts = view["components"]
    total = parts["monthly_total"]
    pct = _pct(view)

    y = 48
    draw.text((left, y), f"LUCAS@FINANCE:~$ SUMMARY --MONTH {view['month']}",
              font=mono(20), fill=dim, anchor="lm")
    y += 40
    draw.line([(left, y), (right, y)], fill=dim, width=2)
    y += 36
    draw.text((left, y), f"RESUMO // {_month_label(view).upper()}",
              font=mono(28), fill=green, anchor="lm")
    y += 62
    draw.text((left, y), "TOTAL DO MÊS", font=mono(20), fill=dim, anchor="lm")
    draw.text((right, y), _money(total), font=mono(46), fill=green, anchor="rm")
    y += 60
    if pct is None:
        draw.text((left, y), "RENDA NAO DEFINIDA", font=mono(20), fill=amber,
                  anchor="lm")
    else:
        draw.text((left, y), f"COMPROMETIDO {pct:>3}%", font=mono(22),
                  fill=green, anchor="lm")
        draw.text((right, y), _bar_text(pct / 100, 22), font=mono(22),
                  fill=green, anchor="rm")
    y += 44
    draw.line([(left, y), (right, y)], fill=dim, width=1)
    y += 40

    draw.text((left, y), ">> COMPOSIÇÃO", font=mono(22), fill=amber, anchor="lm")
    y += 42
    for label, cents in _composition(view):
        share = (cents / total) if total else 0
        draw.text((left, y), label.upper(), font=mono(21), fill=green, anchor="lm")
        draw.text((left + 300, y), _bar_text(share, 16), font=mono(19),
                  fill=dim, anchor="lm")
        draw.text((right, y), _money(cents), font=mono(21), fill=green, anchor="rm")
        y += 38

    y += 14
    draw.line([(left, y), (right, y)], fill=dim, width=1)
    y += 38
    draw.text((left, y), ">> BANCOS", font=mono(22), fill=amber, anchor="lm")
    y += 40
    for card in _banks(view)[:5]:
        draw.text((left, y), card["bank"].upper(), font=mono(21), fill=green,
                  anchor="lm")
        extra = []
        if card["count"]:
            extra.append(f"{card['count']} OPS")
        if card.get("subscriptions_cents"):
            extra.append(f"ASSIN {_money(card['subscriptions_cents'])}")
        if extra:
            draw.text((left + 330, y), " + ".join(extra), font=mono(16),
                      fill=dim, anchor="lm")
        value = _money(card["total_cents"]) if card["total_cents"] else "SEM FATURA"
        draw.text((right, y), value, font=mono(21), fill=green, anchor="rm")
        y += 36

    y += 12
    draw.line([(left, y), (right, y)], fill=dim, width=1)
    y += 36
    draw.text((left, y), ">> PRÓXIMOS MESES", font=mono(22), fill=amber, anchor="lm")
    y += 42
    months = view.get("installment_months") or []
    highest = max((row["cents"] for row in months), default=0) or 1
    for row in months[:6]:
        name = MONTHS_SHORT[int(row["month"][5:]) - 1].upper()
        draw.text((left, y), name, font=mono(20), fill=green, anchor="lm")
        draw.text((left + 92, y), _bar_text(row["cents"] / highest, 16),
                  font=mono(18), fill=dim, anchor="lm")
        draw.text((left + 700, y), _money(row["cents"]), font=mono(19),
                  fill=green, anchor="rm")
        draw.text((right, y), f"RESTA {_money(row.get('pending_cents', 0))}",
                  font=mono(17), fill=dim, anchor="rm")
        y += 42

    y += 10
    draw.text((left, y), "AINDA A PAGAR", font=mono(18), fill=amber, anchor="lm")
    draw.text((right, y), _money(view.get("installments_pending_cents", 0)),
              font=mono(22), fill=green, anchor="rm")

    y = CANVAS[1] - 86
    draw.text((left, y), _freshness(view), font=mono(17), fill=dim, anchor="lm")
    draw.text((right, y), now.strftime("%Y-%m-%d %H:%M"), font=mono(17),
              fill=dim, anchor="rm")
    draw.text((left, y + 30), "LUCAS@FINANCE:~$ ", font=mono(18), fill=dim,
              anchor="lm")
    draw.rectangle((left + 196, y + 20, left + 208, y + 40), fill=green)
    return _png(image)


# --------------------------------------------------------------------------
# 3. Editorial (Swiss minimal)
# --------------------------------------------------------------------------


def render_editorial(view: dict, now: datetime) -> bytes:
    paper = (247, 245, 240)
    ink = (24, 24, 24)
    mute = (120, 118, 112)
    accent = (200, 70, 45)
    image = Image.new("RGB", CANVAS, paper)
    draw = ImageDraw.Draw(image)
    left, right = 72, CANVAS[0] - 72
    parts = view["components"]
    total = parts["monthly_total"]
    pct = _pct(view)
    spaced = lambda text: " ".join(text.upper())

    draw.text((left, 64), spaced("resumo"), font=_font("bold", 16), fill=ink, anchor="lm")
    draw.text((right, 64), now.strftime("%d.%m.%Y"), font=_font("regular", 16),
              fill=mute, anchor="rm")
    draw.line([(left, 88), (right, 88)], fill=ink, width=1)

    draw.text((left, 130), _month_label(view), font=_font("serif", 52),
              fill=ink, anchor="lm")
    draw.text((left, 250), spaced("total do mês"), font=_font("bold", 14),
              fill=mute, anchor="lm")
    draw.text((left, 320), _money(total), font=_font("bold", 86), fill=ink, anchor="lm")

    if pct is not None:
        draw.text((left, 410), spaced(f"{pct}% comprometido"), font=_font("bold", 14),
                  fill=mute, anchor="lm")
        draw.rectangle((left, 438, right, 442), fill=(220, 216, 208))
        draw.rectangle((left, 438, left + (right - left) * min(pct, 100) / 100, 442),
                       fill=accent)
        draw.text((right, 410), spaced(f"{100 - pct}% livre"), font=_font("bold", 14),
                  fill=mute, anchor="rm")
    else:
        draw.text((left, 410), spaced("renda não definida"), font=_font("bold", 14),
                  fill=mute, anchor="lm")

    y = 500
    draw.line([(left, y), (right, y)], fill=ink, width=1)
    y += 26
    draw.text((left, y), spaced("composição"), font=_font("bold", 13), fill=mute, anchor="lm")
    y += 44
    for label, cents in _composition(view):
        draw.text((left, y), label, font=_font("regular", 24), fill=ink, anchor="lm")
        draw.text((right, y), _money(cents), font=_font("regular", 24), fill=ink, anchor="rm")
        share = (cents / total) if total else 0
        draw.rectangle((left, y + 26, right, y + 28), fill=(224, 220, 213))
        draw.rectangle((left, y + 26, left + (right - left) * share, y + 28),
                       fill=accent)
        y += 54

    y += 14
    draw.line([(left, y), (right, y)], fill=ink, width=1)
    y += 26
    draw.text((left, y), spaced("bancos ativos"), font=_font("bold", 13), fill=mute, anchor="lm")
    y += 42
    for card in _banks(view)[:5]:
        draw.text((left, y), card["bank"], font=_font("regular", 22), fill=ink, anchor="lm")
        detail = f"{card['count']} ops"
        if card.get("subscriptions_cents"):
            detail += f" · assin. {_money(card['subscriptions_cents'])}"
        draw.text((left + 300, y), detail, font=_font("regular", 15), fill=mute, anchor="lm")
        value = _money(card["total_cents"]) if card["total_cents"] else "—"
        draw.text((right, y), value, font=_font("regular", 22), fill=ink, anchor="rm")
        y += 42

    y += 12
    draw.line([(left, y), (right, y)], fill=ink, width=1)
    y += 26
    draw.text((left, y), spaced("próximos meses"), font=_font("bold", 13), fill=mute, anchor="lm")
    y += 44
    months = view.get("installment_months") or []
    highest = max((row["cents"] for row in months), default=0) or 1
    slot = (right - left) / 6
    for index, row in enumerate(months[:6]):
        centre = left + slot * index + slot / 2
        draw.text((centre, y), MONTHS_SHORT[int(row["month"][5:]) - 1],
                  font=_font("regular", 16), fill=mute, anchor="mm")
        height = int(round(row["cents"] / highest * 110))
        draw.rectangle((centre - 20, y + 26 + (110 - height), centre + 20, y + 136),
                       fill=ink)
        draw.text((centre, y + 158), _compact(row["cents"]), font=_font("regular", 15),
                  fill=ink, anchor="mm")

    draw.text((left, CANVAS[1] - 60), _freshness(view), font=_font("regular", 15),
              fill=mute, anchor="lm")
    draw.text((right, CANVAS[1] - 60), spaced("renda omitida"), font=_font("bold", 11),
              fill=mute, anchor="rm")
    return _png(image)


# --------------------------------------------------------------------------
# 4. Dark dashboard
# --------------------------------------------------------------------------


def render_dashboard(view: dict, now: datetime) -> bytes:
    background = (12, 19, 34)
    card_bg = (22, 32, 58)
    text = (236, 241, 250)
    mute = (138, 152, 178)
    mint = (61, 220, 151)
    amber = (255, 183, 3)
    rose = (255, 107, 129)
    image = Image.new("RGB", CANVAS, background)
    draw = ImageDraw.Draw(image)
    left, right = 56, CANVAS[0] - 56
    parts = view["components"]
    total = parts["monthly_total"]
    pct = _pct(view)

    draw.text((left, 58), "Resumo financeiro", font=_font("bold", 28), fill=text, anchor="lm")
    draw.text((right, 58), _month_label(view).capitalize(), font=_font("regular", 20),
              fill=mute, anchor="rm")

    hero = (left, 100, right, 380)
    draw.rounded_rectangle(hero, radius=26, fill=card_bg)
    draw.text((left + 34, 140), "TOTAL DO MÊS", font=_font("bold", 15), fill=mute, anchor="lm")
    draw.text((left + 34, 236), _money(total), font=_font("bold", 64), fill=text, anchor="lm")
    draw.text((left + 34, 318), _freshness(view), font=_font("regular", 16), fill=mute, anchor="lm")

    ring = (right - 250, 140, right - 50, 340)
    draw.arc(ring, start=-90, end=270, fill=(40, 55, 90), width=20)
    if pct is not None:
        draw.arc(ring, start=-90, end=-90 + 360 * min(pct, 100) / 100,
                 fill=mint if pct <= 100 else rose, width=20)
        draw.text((ring[0] + 100, ring[1] + 92), f"{pct}%", font=_font("bold", 40),
                  fill=text, anchor="mm")
        draw.text((ring[0] + 100, ring[1] + 126), "comprometido", font=_font("regular", 14),
                  fill=mute, anchor="mm")
    else:
        draw.text((ring[0] + 100, ring[1] + 108), "—", font=_font("bold", 40),
                  fill=mute, anchor="mm")

    panel = (left, 404, right, 700)
    draw.rounded_rectangle(panel, radius=26, fill=card_bg)
    draw.text((left + 34, 444), "Composição", font=_font("bold", 20), fill=text, anchor="lm")
    y = 500
    palette = (mint, amber, (108, 156, 255), rose)
    for index, (label, cents) in enumerate(_composition(view)):
        draw.text((left + 34, y), label, font=_font("regular", 20), fill=mute, anchor="lm")
        draw.text((right - 34, y), _money(cents), font=_font("bold", 20), fill=text, anchor="rm")
        share = (cents / total) if total else 0
        track = (left + 190, y + 18, right - 34, y + 28)
        draw.rounded_rectangle(track, radius=5, fill=(38, 50, 80))
        if share > 0:
            draw.rounded_rectangle((track[0], track[1], track[0] + (track[2] - track[0]) * share,
                                    track[3]), radius=5, fill=palette[index % 4])
        y += 50

    panel = (left, 724, right, 1010)
    draw.rounded_rectangle(panel, radius=26, fill=card_bg)
    draw.text((left + 34, 764), "Bancos ativos", font=_font("bold", 20), fill=text, anchor="lm")
    y = 812
    for card in _banks(view)[:5]:
        draw.ellipse((left + 34, y - 7, left + 48, y + 7), fill=mint)
        draw.text((left + 62, y), card["bank"], font=_font("regular", 19), fill=text, anchor="lm")
        detail = f"{card['count']} ops"
        if card.get("subscriptions_cents"):
            detail += f" · assin. {_money(card['subscriptions_cents'])}"
        draw.text((left + 330, y), detail, font=_font("regular", 14), fill=mute, anchor="lm")
        value = _money(card["total_cents"]) if card["total_cents"] else "sem fatura"
        draw.text((right - 34, y), value, font=_font("bold", 19), fill=text, anchor="rm")
        y += 38

    panel = (left, 1034, right, 1330)
    draw.rounded_rectangle(panel, radius=26, fill=card_bg)
    draw.text((left + 34, 1074), "Próximos meses", font=_font("bold", 20), fill=text, anchor="lm")
    months = view.get("installment_months") or []
    highest = max((row["cents"] for row in months), default=0) or 1
    slot = (right - left - 80) / 6
    base = 1288
    for index, row in enumerate(months[:6]):
        centre = left + 40 + slot * index + slot / 2
        height = int(round(row["cents"] / highest * 120))
        draw.rounded_rectangle((centre - 24, base - height, centre + 24, base),
                               radius=8, fill=mint)
        draw.text((centre, base + 18), MONTHS_SHORT[int(row["month"][5:]) - 1],
                  font=_font("regular", 15), fill=mute, anchor="mm")
        draw.text((centre, base - height - 16), _compact(row["cents"]),
                  font=_font("bold", 14), fill=text, anchor="mm")

    draw.text((right, CANVAS[1] - 44), "renda omitida", font=_font("regular", 13),
              fill=mute, anchor="rm")
    return _png(image)


# --------------------------------------------------------------------------
# 5. Receipt
# --------------------------------------------------------------------------


def _leader(draw, y, label, value, font, left, right, fill=(40, 40, 40)) -> None:
    draw.text((left, y), label, font=font, fill=fill, anchor="lm")
    value_width = draw.textlength(value, font=font)
    label_width = draw.textlength(label, font=font)
    dots_start = left + label_width + 10
    dots_end = right - value_width - 10
    if dots_end > dots_start:
        dot = "·"
        step = draw.textlength(dot * 2, font=font)
        x = dots_start
        while x < dots_end:
            draw.text((x, y), dot, font=font, fill=(150, 150, 150), anchor="lm")
            x += step
    draw.text((right, y), value, font=font, fill=fill, anchor="rm")


def render_receipt(view: dict, now: datetime) -> bytes:
    paper = (255, 253, 246)
    ink = (38, 36, 32)
    mute = (130, 124, 112)
    image = Image.new("RGB", CANVAS, paper)
    draw = ImageDraw.Draw(image)
    mono = lambda size: _font("mono", size)
    left, right = 76, CANVAS[0] - 76
    parts = view["components"]
    total = parts["monthly_total"]
    pct = _pct(view)

    y = 64
    draw.text(((left + right) / 2, y), "RESUMO DO MÊS", font=mono(30), fill=ink, anchor="mm")
    y += 40
    draw.text(((left + right) / 2, y), _month_label(view).upper(),
              font=mono(18), fill=mute, anchor="mm")
    y += 34
    draw.text(((left + right) / 2, y), now.strftime("%d/%m/%Y  %H:%M"),
              font=mono(16), fill=mute, anchor="mm")
    y += 36
    draw.text((left, y), "- " * 30, font=mono(18), fill=mute, anchor="lm")
    y += 40

    _leader(draw, y, "TOTAL DO MÊS", _money(total), mono(26), left, right)
    y += 38
    if pct is not None:
        _leader(draw, y, "COMPROMETIDO", f"{pct}%", mono(20), left, right)
        y += 30
        draw.text((left, y), "renda omitida por privacidade", font=mono(14),
                  fill=mute, anchor="lm")
        y += 34
    else:
        draw.text((left, y), "renda nao definida", font=mono(16), fill=mute, anchor="lm")
        y += 34
    draw.text((left, y), "- " * 30, font=mono(18), fill=mute, anchor="lm")
    y += 38

    draw.text((left, y), "COMPOSIÇÃO", font=mono(18), fill=ink, anchor="lm")
    y += 34
    for label, cents in _composition(view):
        _leader(draw, y, label.upper(), _money(cents), mono(20), left, right)
        y += 32

    y += 12
    draw.text((left, y), "- " * 30, font=mono(18), fill=mute, anchor="lm")
    y += 36
    draw.text((left, y), "BANCOS ATIVOS", font=mono(18), fill=ink, anchor="lm")
    y += 34
    for card in _banks(view)[:5]:
        value = _money(card["total_cents"]) if card["total_cents"] else "sem fatura"
        _leader(draw, y, card["bank"].upper(), value, mono(20), left, right)
        y += 24
        detail = f"{card['count']} ops"
        if card.get("subscriptions_cents"):
            detail += f"  assin {_money(card['subscriptions_cents'])}"
        draw.text((left + 12, y), detail, font=mono(14), fill=mute, anchor="lm")
        y += 24

    y += 8
    draw.text((left, y), "- " * 30, font=mono(18), fill=mute, anchor="lm")
    y += 34
    draw.text((left, y), "PRÓXIMOS MESES", font=mono(18), fill=ink, anchor="lm")
    y += 32
    months = view.get("installment_months") or []
    for start in range(0, len(months[:6]), 3):
        chunk = months[start:start + 3]
        cells = "   ".join(
            f"{MONTHS_SHORT[int(row['month'][5:]) - 1]} {_compact(row['cents']):>6}"
            for row in chunk)
        draw.text((left, y), cells, font=mono(19), fill=ink, anchor="lm")
        y += 30

    y += 10
    draw.text((left, y), "= " * 30, font=mono(18), fill=ink, anchor="lm")
    y += 40
    draw.text((left, y), _freshness(view), font=mono(15), fill=mute, anchor="lm")

    # Fake barcode from the month and total, so it looks the part.
    seed = hashlib.sha256(f"{view['month']}:{total}".encode()).digest()
    x = left
    bar_bottom = CANVAS[1] - 84
    for index, byte in enumerate(seed):
        width = 3 + (byte % 5)
        if index % 2 == 0:
            draw.rectangle((x, bar_bottom - 48, x + width, bar_bottom), fill=ink)
        x += width + 3
    draw.text(((left + right) / 2, CANVAS[1] - 44),
              "obrigado pela atencao  *  finance", font=mono(14), fill=mute, anchor="mm")
    return _png(image)


_RENDERERS = {
    "win98": render_win98,
    "terminal": render_terminal,
    "editorial": render_editorial,
    "dashboard": render_dashboard,
    "receipt": render_receipt,
}


def render(view: dict, style: str = "win98", now: datetime | None = None) -> bytes:
    renderer = _RENDERERS.get(style, render_win98)
    return renderer(view, now or datetime.now())
