"""Credit card statement cycles with a separate user-set cutoff per card.

Inter retains its original one-month-ahead bill labels: purchases through day 22
go to the following month's bill. Itaú's day-8 cycle labels purchases after the
prior cutoff through this month's cutoff as this month's bill.
"""

from datetime import date, timedelta
import calendar
import re

from . import db

SETTING_CUTOFF = "statement_cutoff_day"
DEFAULT_CUTOFFS = {"Inter": 22, "Itaú": 8}


def _cutoff_key(bank: str) -> str:
    import unicodedata
    key = unicodedata.normalize("NFKD", bank).encode("ascii", "ignore").decode()
    suffix = re.sub(r"[^a-z0-9]+", "_", key.casefold()).strip("_") or "card"
    return f"{SETTING_CUTOFF}_{suffix}"


def cutoff_day(bank: str = "Inter") -> int:
    raw = db.get_setting(_cutoff_key(bank))
    if not raw:
        return DEFAULT_CUTOFFS.get(bank, 8)
    try:
        day = int(raw)
    except ValueError:
        return DEFAULT_CUTOFFS.get(bank, 8)
    return max(1, min(day, 31))


def save_cutoff(day: int, bank: str = "Inter") -> None:
    db.set_setting(_cutoff_key(bank), str(max(1, min(int(day), 31))))


def statement_for_date(occurred_on: str, cutoff: int | None = None,
                       bank: str = "Inter") -> str:
    """Which statement month contains this purchase."""
    cutoff = cutoff if cutoff is not None else cutoff_day(bank)
    d = date.fromisoformat(occurred_on)
    effective_cutoff = min(cutoff, calendar.monthrange(d.year, d.month)[1])
    if bank.casefold() == "itaú":
        offset = 0 if d.day <= effective_cutoff else 1
    else:
        # Preserve the pre-Itaú Inter mapping: the cutoff closes the following
        # month's bill, so day 22 in October belongs to November; later dates
        # move to December.
        offset = 1 if d.day <= effective_cutoff else 2
    return db.shift_month(d.strftime("%Y-%m"), offset)


def statement_period(statement: str, cutoff: int | None = None,
                     bank: str = "Inter") -> tuple[str, str]:
    """Inclusive purchase dates that belong on this statement."""
    cutoff = cutoff if cutoff is not None else cutoff_day(bank)
    if bank.casefold() == "itaú":
        start_month = db.shift_month(statement, -1)
        sy, sm = int(start_month[:4]), int(start_month[5:7])
        ey, em = int(statement[:4]), int(statement[5:7])
        start_cutoff = min(cutoff, calendar.monthrange(sy, sm)[1])
        end_cutoff = min(cutoff, calendar.monthrange(ey, em)[1])
        start = date(sy, sm, 1) + timedelta(days=start_cutoff)
        return start.isoformat(), date(ey, em, end_cutoff).isoformat()

    # Original Inter bill labels close one month before the due month and open
    # the day after the cutoff two months before it.
    start_month = db.shift_month(statement, -2)
    end_month = db.shift_month(statement, -1)
    sy, sm = int(start_month[:4]), int(start_month[5:7])
    ey, em = int(end_month[:4]), int(end_month[5:7])
    start_cutoff = min(cutoff, calendar.monthrange(sy, sm)[1])
    end_cutoff = min(cutoff, calendar.monthrange(ey, em)[1])
    start = date(sy, sm, 1) + timedelta(days=start_cutoff)
    return start.isoformat(), date(ey, em, end_cutoff).isoformat()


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
