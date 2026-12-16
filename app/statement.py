"""Credit card statement cycles, driven by each bank's closing and due days.

A bill is named after the month it is due. Its purchases run from the day after
the previous closing up to and including its closing day:

- Itaú closes on day 6 and is due on day 15 of the same month, so the bill
  named "December" closes on 6 Dec and is due 15 Dec.
- Inter closes on day 22 and is due on day 1 of the next month, so the bill
  named "December" closes on 22 Nov and is due 1 Dec.

The rule follows from the two days: if the due day comes after the closing day,
the bill is due in the closing month; otherwise it is due the month after.
Banks without a due day keep the original rule (Itaú: closing month, others:
month after).
"""

from datetime import date, timedelta
import calendar
import re

from . import db

SETTING_CUTOFF = "statement_cutoff_day"
DEFAULT_CUTOFFS = {"Inter": 22, "Itaú": 8}


def _cutoff_key(bank: str) -> str:
    """Settings key used before banks had records; kept for the one-time import."""
    import unicodedata
    key = unicodedata.normalize("NFKD", bank).encode("ascii", "ignore").decode()
    suffix = re.sub(r"[^a-z0-9]+", "_", key.casefold()).strip("_") or "card"
    return f"{SETTING_CUTOFF}_{suffix}"


def cutoff_day(bank: str = "Inter") -> int:
    """The closing day of this bank's bill (the last day it includes)."""
    stored = db.bank_closing_day(bank)
    if stored:
        return stored
    return DEFAULT_CUTOFFS.get(bank, 8)


def due_day(bank: str = "Inter") -> int | None:
    """The day of the month the bill must be paid, when it is known."""
    return db.bank_due_day(bank)


def save_cutoff(day: int, bank: str = "Inter") -> None:
    db.set_bank_days(bank, closing_day=max(1, min(int(day), 31)))


def label_offset(bank: str = "Inter") -> int:
    """Months between a bill's closing month and the month it is named after."""
    closing = cutoff_day(bank)
    due = due_day(bank)
    if due is None:
        return 0 if bank.casefold() == "itaú" else 1
    return 0 if due > closing else 1


def _closing_offset(occurred: date, cutoff: int) -> int:
    effective = min(cutoff, calendar.monthrange(occurred.year, occurred.month)[1])
    return 0 if occurred.day <= effective else 1


def statement_for_date(occurred_on: str, cutoff: int | None = None,
                       bank: str = "Inter") -> str:
    """Which statement month contains this purchase."""
    cutoff = cutoff if cutoff is not None else cutoff_day(bank)
    d = date.fromisoformat(occurred_on)
    closing_month = db.shift_month(d.strftime("%Y-%m"), _closing_offset(d, cutoff))
    return db.shift_month(closing_month, label_offset(bank))


def _closing_date(month: str, cutoff: int) -> date:
    year, number = int(month[:4]), int(month[5:7])
    last = calendar.monthrange(year, number)[1]
    return date(year, number, min(cutoff, last))


def statement_period(statement: str, cutoff: int | None = None,
                     bank: str = "Inter") -> tuple[str, str]:
    """Inclusive purchase dates that belong on this statement."""
    cutoff = cutoff if cutoff is not None else cutoff_day(bank)
    closing_month = db.shift_month(statement, -label_offset(bank))
    previous = db.shift_month(closing_month, -1)
    start = _closing_date(previous, cutoff) + timedelta(days=1)
    end = _closing_date(closing_month, cutoff)
    return start.isoformat(), end.isoformat()


def due_date(statement: str, bank: str = "Inter") -> date | None:
    """When this statement's bill must be paid, or None without a due day."""
    day = due_day(bank)
    if day is None:
        return None
    year, number = int(statement[:4]), int(statement[5:7])
    last = calendar.monthrange(year, number)[1]
    return date(year, number, min(day, last))


def period_label(statement: str, cutoff: int | None = None,
                 bank: str = "Inter") -> str:
    start, end = statement_period(statement, cutoff, bank)
    return f"{start} – {end}"


def current_statement(today: date | None = None, cutoff: int | None = None,
                      bank: str = "Inter") -> str:
    """Statement purchases are accumulating toward right now."""
    return statement_for_date((today or date.today()).isoformat(), cutoff, bank)


def next_statement(today: date | None = None, cutoff: int | None = None,
                   bank: str = "Inter") -> str:
    return db.shift_month(current_statement(today, cutoff, bank), 1)


def available_statements(cutoff: int | None = None,
                         bank: str | None = None) -> list[str]:
    seen: set[str] = set()
    with db.connect() as conn:
        rows = conn.execute("SELECT occurred_on, bank FROM transactions").fetchall()
    for row in rows:
        row_bank = bank or row["bank"]
        seen.add(statement_for_date(row["occurred_on"], cutoff, row_bank))
    return sorted(seen, reverse=True)


def sql_statement_filter(month: str, bank: str | None = None) -> tuple[str, list[str]]:
    """SQL predicate matching a bill month using each card's own cutoff."""
    banks = [bank] if bank else db.card_banks()
    clauses = []
    params: list[str] = []
    for card in banks:
        start, end = statement_period(month, bank=card)
        clauses.append("(bank = ? AND occurred_on BETWEEN ? AND ?)")
        params.extend((card, start, end))
    return "(" + " OR ".join(clauses) + ")", params
