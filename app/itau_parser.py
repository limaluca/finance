"""Reader for Itaú's Movimentações card activity screen.

Unlike the Inter statement reader, Itaú puts a day heading above its purchases.
Each purchase has a merchant split over one or more lines, a right-aligned
amount, and usually a "Cartão físico" marker below it. This module deliberately
keeps that layout separate from the existing Inter reader.
"""

import re
import unicodedata
from datetime import date, timedelta

from . import config
from .parsing import (CURRENCY_PATTERN, Line, ParsedTransaction, _WITH_CENTS,
                      find_amount, find_date, looks_like_date_header,
                      parse_amount_to_cents)

_CARD_PHYSICAL = re.compile(r"^cartao\s+(?:fisico|tisico|f[l1i]sico)$", re.IGNORECASE)
_ITAU_MARKER = re.compile(r"\b(?:itau|lan[cç]amentos)\b", re.IGNORECASE)
_CHROME = re.compile(
    r"^(?:filtros?|antecipar pagamento|lan[cç]amentos|cart[aã]o f[ií]sico)$",
    re.IGNORECASE,
)
_MONTH_WORDS = {"jan", "fev", "mar", "abr", "mai", "jun", "jul",
                "ago", "set", "out", "nov", "dez"}
_ITAU_CARD_TITLE = re.compile(r"azul\s+itau\s+gold", re.IGNORECASE)
_TIME_ONLY = re.compile(r"^\d{1,2}:\d{2}\b")
_TIMELINE_TITLE = re.compile(r"linha\s+do\s+tempo\s+do\s+cart[aã]o", re.IGNORECASE)
_APPLE_PAY = re.compile(r"^apple\s*pay$", re.IGNORECASE)
_CANCELLED = re.compile(
    r"\b(?:cancelad[ao]s?|cancelled|negad[ao]s?|recusad[ao]s?|declined)\b",
    re.IGNORECASE)
# The timeline drops a "Fatura Fechada / R$ 2.173,40 / Vence em 15/12/2026"
# card between the open bill and the closed one. It is a bill summary, not a
# purchase, and must never be imported as a transaction.
_BILL_SUMMARY = re.compile(
    r"^(?:fatura\s+(?:fechada|fechado|aberta|aberto|atual)|"
    r"pagar\s+fatura|vence\s+em\b|compras\s+parcelas\s+fatura)",
    re.IGNORECASE,
)
_TIMELINE_DATE = re.compile(
    r"^(?:(?:hoje|ontem),?\s*)?(\d{1,2})\s+de\s+([a-zç]+)\.?$",
    re.IGNORECASE,
)
_TIMELINE_MONTHS = {
    "jan": 1, "janeiro": 1, "fev": 2, "fevereiro": 2, "mar": 3,
    "marco": 3, "abr": 4, "abril": 4, "mai": 5, "maio": 5,
    "jun": 6, "junho": 6, "jul": 7, "julho": 7, "ago": 8,
    "agosto": 8, "set": 9, "setembro": 9, "out": 10, "outubro": 10,
    "nov": 11, "novembro": 11, "dez": 12, "dezembro": 12,
}
_CITY_TAIL = re.compile(
    r"(?:sao\s*(?:luis|paulo|jose(?:\s*de\s*r(?:ibamar|bra|ba)?)?)|"
    r"rio\s*de\s*janeir(?:o|bra|br))(?:\s*(?:ma|sp|bra|br|ce))?$",
    re.IGNORECASE,
)
_MONTH_NUMBERS = {
    "jan": 1, "janeiro": 1, "january": 1,
    "fev": 2, "feb": 2, "fevereiro": 2, "february": 2,
    "mar": 3, "marco": 3, "march": 3,
    "abr": 4, "apr": 4, "abril": 4, "april": 4,
    "mai": 5, "may": 5, "maio": 5,
    "jun": 6, "june": 6, "junho": 6,
    "jul": 7, "july": 7, "julho": 7,
    "ago": 8, "aug": 8, "agosto": 8, "august": 8,
    "set": 9, "sep": 9, "sept": 9, "setembro": 9, "september": 9,
    "out": 10, "oct": 10, "outubro": 10, "october": 10,
    "nov": 11, "novembro": 11, "november": 11,
    "dez": 12, "dec": 12, "dezembro": 12, "december": 12,
}


def _is_screen_header(line: Line) -> bool:
    text = _fold(line.text)
    months = set(re.findall(r"[a-z]+", text)) & _MONTH_WORDS
    return bool(_ITAU_CARD_TITLE.search(text)) or len(months) >= 2


def _fold(text: str) -> str:
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()


def _header_date(line: Line, today: date) -> date | None:
    match = find_date(line.text, today=today)
    if match and not match.ambiguous and looks_like_date_header(line.text, match):
        return match.value
    return None


def looks_like_itau(lines: list[Line]) -> bool:
    """Recognize Itaú independently of the Inter statement template."""
    physical_markers = sum(bool(_CARD_PHYSICAL.fullmatch(_fold(line.text.strip())))
                           for line in lines)
    dated_groups = sum(_header_date(line, date.today()) is not None for line in lines)
    has_itau_heading = any(_ITAU_MARKER.search(line.text) for line in lines)
    return physical_markers > 0 and (dated_groups > 0 or has_itau_heading)


def looks_like_timeline(lines: list[Line]) -> bool:
    """Recognize Itaú's card timeline, whose dates head groups of purchases."""
    has_title = any(_TIMELINE_TITLE.search(_fold(line.text)) for line in lines)
    has_payment_marker = any(_APPLE_PAY.fullmatch(line.text.strip()) for line in lines)
    has_date = any(_TIMELINE_DATE.fullmatch(_fold(line.text.strip())) for line in lines)
    return has_title and has_payment_marker and has_date


def _timeline_date(text: str, reference: date) -> date | None:
    match = _TIMELINE_DATE.fullmatch(_fold(text.strip()))
    if not match:
        return None
    day, month_name = int(match.group(1)), match.group(2)
    month = _TIMELINE_MONTHS.get(month_name)
    if month is None:
        return None
    candidates = []
    for year in (reference.year - 1, reference.year, reference.year + 1):
        try:
            candidates.append(date(year, month, day))
        except ValueError:
            continue
    return min(candidates, key=lambda value: abs((value - reference).days)) if candidates else None


def parse_timeline(lines: list[Line], reference_date: date | None = None,
                   default_currency: str | None = None) -> list[ParsedTransaction]:
    """Read Itaú's card timeline and omit entries explicitly marked canceled."""
    reference = reference_date or date.today()
    currency = default_currency or config.CURRENCY
    day: date | None = None
    merchant_parts: list[str] = []
    raw_parts: list[str] = []
    confidence: list[float] = []
    cancelled = False
    results: list[ParsedTransaction] = []

    def reset() -> None:
        nonlocal merchant_parts, raw_parts, confidence, cancelled
        merchant_parts = []
        raw_parts = []
        confidence = []
        cancelled = False

    for line in lines:
        text = line.text.strip()
        header_date = _timeline_date(text, reference)
        if header_date is not None:
            day = header_date
            reset()
            continue
        if _TIMELINE_TITLE.search(_fold(text)) or _TIME_ONLY.match(text):
            continue
        if _APPLE_PAY.fullmatch(text):
            # Every timeline item starts with its payment rail.
            reset()
            continue
        if _BILL_SUMMARY.search(_fold(text)):
            # "Fatura Fechada" / "Vence em ..." are the bill summary card, not a
            # purchase. Clear any pending merchant so its total is not emitted.
            reset()
            continue

        if _CANCELLED.search(text):
            cancelled = True
        money = _amount(line)
        if money:
            cents, amount_raw = money
            # A refund/estorno appears with a minus sign and must keep it so it
            # reduces the bill. Purchases stay positive.
            if cents and not cancelled and day is not None:
                # Keep only the merchant portion if OCR put its amount in the
                # same text box. The installment suffix belongs to the amount.
                amount_match = find_amount(text)
                inline_merchant = text[:amount_match.start].strip() if amount_match else ""
                if inline_merchant:
                    merchant_parts.append(_CANCELLED.sub("", inline_merchant).strip())
                    raw_parts.append(inline_merchant)
                merchant = _clean_merchant(merchant_parts)
                if merchant:
                    results.append(ParsedTransaction(
                        merchant=merchant,
                        amount_cents=cents,
                        occurred_on=day.isoformat(),
                        currency=currency,
                        raw_line=" | ".join(raw_parts + [amount_raw]),
                        confidence=round(sum(confidence + [line.confidence]) /
                                         max(1, len(confidence) + 1), 3),
                        date_source="header",
                        bank="Itaú",
                        source_format="itau-timeline",
                    ))
            reset()
            continue

        fragment = text
        if _CANCELLED.search(fragment):
            fragment = _CANCELLED.sub("", fragment).strip()
        fragment = re.sub(r"^\s*(?:y[oô]i|4[oô0]i|49)\s+", "", fragment,
                          flags=re.IGNORECASE)
        fragment = fragment.strip(" |>›")
        if fragment and not _APPLE_PAY.fullmatch(fragment):
            merchant_parts.append(fragment)
            raw_parts.append(text)
            confidence.append(line.confidence)

    return results


def _month_label(text: str) -> tuple[int, int | None] | None:
    folded = re.sub(r"\.", "", _fold(text)).strip()
    match = re.fullmatch(r"([a-z]+)(?:\s+(\d{2}|\d{4}))?", folded)
    if not match or match.group(1) not in _MONTH_NUMBERS:
        return None
    year = int(match.group(2)) if match.group(2) else None
    if year is not None and year < 100:
        year += 2000
    return _MONTH_NUMBERS[match.group(1)], year


def extract_statement_total(lines: list[Line], statement_month: str) -> int | None:
    """Read the selected Itaú bill total from its month and amount carousel.

    The selected bill month is supplied by the app's Itaú cutoff rule. Matching
    the month label to the amount by screen position keeps the Jan/Feb future
    installment previews from being mistaken for the current bill total.
    """
    try:
        year, month = map(int, statement_month.split("-", 1))
    except (AttributeError, TypeError, ValueError):
        return None
    if not any(_ITAU_CARD_TITLE.search(line.text) for line in lines):
        return None

    for month_line in lines:
        if month_line.center_y > 0.35:
            continue
        labels = [(box, _month_label(box.text)) for box in month_line.boxes]
        labels = [(box, value) for box, value in labels if value]
        if len(labels) < 2:
            continue
        target = next((box for box, (label_month, label_year) in labels
                       if label_month == month
                       and (label_year is None or label_year == year)), None)
        if target is None:
            continue

        amount_lines = []
        for amount_line in lines:
            if abs(amount_line.center_y - month_line.center_y) > 0.08:
                continue
            values = []
            for box in amount_line.boxes:
                match = re.search(
                    rf"{CURRENCY_PATTERN}\s*({_WITH_CENTS})", box.text,
                    flags=re.IGNORECASE)
                if match:
                    cents = parse_amount_to_cents(match.group(1))
                    if cents is not None:
                        values.append((box, cents))
            if len(values) >= len(labels):
                amount_lines.append((abs(amount_line.center_y - month_line.center_y),
                                     values))
        if not amount_lines:
            continue
        _, values = min(amount_lines, key=lambda item: item[0])
        target_x = target.x + target.width / 2
        amount_box, cents = min(
            values, key=lambda item: abs(item[0].x + item[0].width / 2 - target_x))
        if abs(amount_box.x + amount_box.width / 2 - target_x) <= 0.15:
            return cents
    return None


def _amount(line: Line) -> tuple[int, str] | None:
    # The amount sits on the right. Prefer that box so merchant text containing
    # numbers cannot be mistaken for the purchase value.
    candidates = []
    for box in line.boxes:
        found = find_amount(box.text)
        if found and found.cents and (box.x >= 0.5 or CURRENCY_PATTERN.lower() in box.text.lower()):
            candidates.append((box.x, found.cents, box.text))
    if len(candidates) > 1:
        # The statement carousel at the top shows several totals on one line;
        # a real purchase row has a single right-aligned amount.
        return None
    if candidates:
        _, cents, raw = max(candidates, key=lambda item: item[0])
        return cents, raw.strip()
    found = find_amount(line.text)
    if found and found.cents:
        return found.cents, line.text[found.start:found.end].strip()
    return None


def _merchant_fragment(line: Line) -> str:
    if _is_screen_header(line):
        return ""
    parts = []
    for box in line.boxes:
        text = box.text.strip()
        if (box.x >= 0.67 or not text or find_amount(text)
                or re.search(CURRENCY_PATTERN, text, re.IGNORECASE)
                or _TIME_ONLY.match(text)):
            continue
        if _CHROME.match(_fold(text)):
            continue
        if _header_date(line, date.today()) is not None:
            continue
        parts.append(text.strip(" |>›"))
    return " ".join(p for p in parts if p).strip()


def _clean_merchant(parts: list[str]) -> str:
    from .statement_parser import strip_location

    text = re.sub(r"\s+", " ", " ".join(parts)).strip(" .|›>")
    text = re.sub(r"\s+Cart[aã]o\s+f[ií]sico\s*$", "", text, flags=re.IGNORECASE)
    # Itaú OCR often fuses the city into the merchant and drops spaces from
    # the state tail: e.g. "turismosao luisbra" or "help.usao paulobra".
    folded = _fold(text)
    if re.search(r"help\.\s*u?sao\s*paulo", folded):
        return "Uber"
    city = _CITY_TAIL.search(folded)
    if city:
        text = text[:city.start()].rstrip(" .,-")
        text = re.sub(r"\s+c$", "", text, flags=re.IGNORECASE)
    text = re.sub(r"[.\s]+u$", "", text, flags=re.IGNORECASE)
    return strip_location(text) if text else ""


def parse(lines: list[Line], reference_date: date | None = None,
          default_currency: str | None = None) -> list[ParsedTransaction]:
    reference = reference_date or date.today()
    currency = default_currency or config.CURRENCY
    first_header = next((d for line in lines if (d := _header_date(line, reference))), None)
    day: date | None = None
    merchant_parts: list[str] = []
    raw_parts: list[str] = []
    confidences: list[float] = []
    amount_cents: int | None = None
    amount_raw = ""
    results: list[ParsedTransaction] = []

    def finish() -> None:
        nonlocal merchant_parts, raw_parts, confidences, amount_cents, amount_raw
        merchant = _clean_merchant(merchant_parts)
        # Keep refunds/estornos as negative amounts so they reduce the bill.
        # Zero/empty readings are still ignored.
        if merchant and amount_cents:
            if day is not None:
                occurred = day
                date_source = "header"
            elif first_header is not None:
                occurred = first_header + timedelta(days=1)
                date_source = "guess"
            else:
                occurred = reference
                date_source = "fallback"
            results.append(ParsedTransaction(
                merchant=merchant,
                amount_cents=amount_cents,
                occurred_on=occurred.isoformat(),
                currency=currency,
                raw_line=" | ".join(raw_parts + ([amount_raw] if amount_raw else [])),
                confidence=round(sum(confidences) / len(confidences), 3)
                if confidences else 0.0,
                date_source=date_source,
                bank="Itaú",
                source_format="itau",
            ))
        merchant_parts = []
        raw_parts = []
        confidences = []
        amount_cents = None
        amount_raw = ""

    for line in lines:
        if _is_screen_header(line):
            continue
        header = _header_date(line, reference)
        if header is not None:
            finish()
            day = header
            continue

        folded = _fold(line.text.strip())
        if _BILL_SUMMARY.search(folded):
            # A bill-summary card ("Fatura Fechada" + total + "Vence em ...")
            # is not a purchase. Discard anything pending so its total cannot
            # be saved as spending.
            merchant_parts = []
            raw_parts = []
            confidences = []
            amount_cents = None
            amount_raw = ""
            continue
        if _CARD_PHYSICAL.fullmatch(folded):
            finish()
            continue

        money = _amount(line)
        fragment = _merchant_fragment(line)
        if money and amount_cents is not None:
            finish()
        if fragment:
            merchant_parts.append(fragment)
            raw_parts.append(fragment)
            confidences.append(line.confidence)
        if money:
            amount_cents, amount_raw = money
            confidences.append(line.confidence)

    finish()
    return results


def parse_boxes(boxes, **kwargs) -> list[ParsedTransaction]:
    from .parsing import group_boxes_into_lines

    return parse(group_boxes_into_lines(boxes), **kwargs)
