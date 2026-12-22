"""Reader for C6 Bank's "Transações" screen.

Each purchase is four lines: the date (``15/12``), the merchant with its amount
on the right, sometimes one more merchant line (``PRI``), and ``Cartão final
6925`` closing the item.  Bill payments (``Inclusão de Pagamento``) and
declined/cancelled rows are skipped.
"""

import re
import unicodedata
from datetime import date

from . import config
from .parsing import (CURRENCY_PATTERN, Line, ParsedTransaction, find_amount)

_CARD_LINE = re.compile(r"^cart[aã]o\s+final\s+\d{4}$", re.IGNORECASE)
_DATE_LINE = re.compile(r"^(\d{1,2})/(\d{1,2})$")
_TIME_LINE = re.compile(r"^\d{1,2}:\d{2}")
_PAYMENT = re.compile(r"\b(?:inclus[aã]o\s+de\s+pagamento|pagamento)\b", re.IGNORECASE)
_CANCELLED = re.compile(
    r"\b(?:cancelad[ao]s?|negad[ao]s?|recusad[ao]s?|cancelled|declined)\b",
    re.IGNORECASE)
_INSTALLMENT = re.compile(r"\bparcela\s+(\d{1,2})\s*(?:de|/)\s*(\d{1,2})\b",
                          re.IGNORECASE)
_HEADER = re.compile(
    r"^(?:buscar|fatura\s+atual|ultimas\s+3\s+faturas|fatura\s+de\s+\w+|"
    r"aberta|compras)\b",
    re.IGNORECASE)
_NAV = re.compile(r"\bc6\s+assistant\b|c6\s+invest|\binicio\b.*\bmenu\b",
                  re.IGNORECASE)


def _fold(text: str) -> str:
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()


def looks_like_c6(lines: list[Line]) -> bool:
    texts = [_fold(line.text.strip()) for line in lines]
    joined = " ".join(texts)
    # A notification banner can cover the "Transações" title; the bill tabs
    # ("Fatura Atual" + "Últimas 3 faturas") identify the screen just as well.
    has_title = (any(text.endswith("transacoes") for text in texts)
                 or ("fatura atual" in joined and "ultimas 3 faturas" in joined))
    has_card = any(_CARD_LINE.match(line.text.strip()) for line in lines)
    has_date = any(_DATE_LINE.match(text) for text in texts)
    return has_title and has_card and has_date


def _resolve_date(day: int, month: int, reference: date) -> date | None:
    """Pick the year that puts DD/MM closest to the screenshot date, never ahead."""
    candidates = []
    for year in (reference.year - 1, reference.year, reference.year + 1):
        try:
            candidates.append(date(year, month, day))
        except ValueError:
            continue
    if not candidates:
        return None
    past = [d for d in candidates if (d - reference).days <= 3]
    pool = past or candidates
    return min(pool, key=lambda d: abs((d - reference).days))


def _amount(line: Line) -> tuple[int, str] | None:
    candidates = []
    for box in line.boxes:
        found = find_amount(box.text)
        if found and found.cents and (box.x >= 0.45
                                      or CURRENCY_PATTERN.lower() in box.text.lower()):
            candidates.append((box.x, found.cents,
                               box.text[found.start:found.end].strip()))
    if candidates:
        _, cents, raw = max(candidates, key=lambda item: item[0])
        return cents, raw
    found = find_amount(line.text)
    if found and found.cents:
        return found.cents, line.text[found.start:found.end].strip()
    return None


def _merchant_text(line: Line) -> str:
    parts = []
    for box in line.boxes:
        text = box.text.strip()
        if not text or find_amount(text) or _CARD_LINE.match(text):
            continue
        if re.fullmatch(r"[:•·|›>]+", text):
            continue
        parts.append(text.strip(" |>›:•·"))
    return " ".join(part for part in parts if part).strip()


def _clean_merchant(text: str) -> str:
    text = re.sub(r"\s+", " ", text).strip(" .|›>:•·")
    return text


def _is_chrome(line: Line) -> bool:
    folded = _fold(line.text.strip())
    if _TIME_LINE.match(line.text.strip()):
        return True
    if folded in ("< transacoes", "transacoes"):
        return True
    return bool(_HEADER.match(folded))


def parse(lines: list[Line], reference_date: date | None = None,
          default_currency: str | None = None) -> list[ParsedTransaction]:
    reference = reference_date or date.today()
    currency = default_currency or config.CURRENCY
    results: list[ParsedTransaction] = []

    day: date | None = None
    merchant_parts: list[str] = []
    raw_parts: list[str] = []
    confidences: list[float] = []
    amount_cents: int | None = None
    amount_raw = ""
    skip_item = False
    installment_number: int | None = None
    installment_total: int | None = None

    def reset_item() -> None:
        nonlocal merchant_parts, raw_parts, confidences, amount_cents
        nonlocal amount_raw, skip_item, installment_number, installment_total
        merchant_parts, raw_parts, confidences = [], [], []
        amount_cents, amount_raw, skip_item = None, "", False
        installment_number, installment_total = None, None

    def add_fragment(fragment: str) -> None:
        nonlocal installment_number, installment_total, skip_item
        match = _INSTALLMENT.search(fragment)
        if match:
            number, total = int(match.group(1)), int(match.group(2))
            if 1 <= number <= total <= 120:
                installment_number, installment_total = number, total
            fragment = (fragment[:match.start()] + " "
                        + fragment[match.end():])
            fragment = re.sub(r"\s+", " ", fragment).strip(" -|:•·")
        if not fragment:
            return
        merchant_parts.append(fragment)
        raw_parts.append(fragment)
        if _PAYMENT.search(fragment) or _CANCELLED.search(fragment):
            skip_item = True

    def finish() -> None:
        merchant = _clean_merchant(" ".join(merchant_parts))
        cancelled = bool(_CANCELLED.search(" ".join(merchant_parts + raw_parts)))
        if (day is not None and amount_cents and merchant
                and not skip_item and not cancelled):
            results.append(ParsedTransaction(
                merchant=merchant,
                amount_cents=amount_cents,
                occurred_on=day.isoformat(),
                installment_number=installment_number,
                installment_total=installment_total,
                currency=currency,
                raw_line=" | ".join(raw_parts + ([amount_raw] if amount_raw else [])),
                confidence=round(sum(confidences) / len(confidences), 3)
                if confidences else 0.0,
                date_source="line",
                bank="C6",
                source_format="c6",
            ))
        reset_item()

    for line in lines:
        text = line.text.strip()
        folded = _fold(text)

        if _NAV.search(folded):
            finish()
            break
        if _CARD_LINE.match(text):
            finish()
            continue
        if _is_chrome(line):
            continue

        date_match = _DATE_LINE.match(text)
        if date_match:
            finish()
            day = _resolve_date(int(date_match.group(1)), int(date_match.group(2)),
                                reference)
            continue

        money = _amount(line)
        if money:
            if amount_cents is not None:
                finish()
            amount_cents, amount_raw = money
            fragment = _merchant_text(line)
            # The installment tag may sit in a box of its own or next to the
            # amount; scan the whole line so neither layout loses it.
            tag = _INSTALLMENT.search(text)
            if tag and "parcela" not in _fold(fragment):
                number, total = int(tag.group(1)), int(tag.group(2))
                if 1 <= number <= total <= 120:
                    installment_number, installment_total = number, total
            if fragment:
                add_fragment(fragment)
            else:
                # Payment rows can have the amount with no merchant text left.
                if _PAYMENT.search(text):
                    skip_item = True
            confidences.append(line.confidence)
            continue

        # Merchant lines can be above the amount (if OCR split them) or below it,
        # always between the date line and "Cartão final".
        if day is not None:
            fragment = _merchant_text(line)
            if fragment:
                add_fragment(fragment)
                if amount_cents is not None:
                    confidences.append(line.confidence)

    finish()
    return results


def parse_boxes(boxes, **kwargs) -> list[ParsedTransaction]:
    from .parsing import group_boxes_into_lines

    return parse(group_boxes_into_lines(boxes), **kwargs)
