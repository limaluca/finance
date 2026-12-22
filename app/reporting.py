"""Summary maths shared by the Summary page and the Telegram snapshot.

Keeping these numbers in one place means the message you read on your phone is
computed exactly like the page you review on the laptop. `app/main.py` imports
`components` and `statement_month_for` from here under its old private names.
"""

from datetime import date

from . import commitments, db, statement

# Settings written by the Overview page. Kept here so the Summary, Overview and
# the Telegram graphic all read the same keys.
INCOME_KEY = "overview_monthly_income_cents"
SAVINGS_KEY = "overview_savings_cents"


def _setting_cents(key: str) -> int | None:
    raw = db.get_setting(key)
    if raw is None or not str(raw).strip():
        return None
    try:
        return int(raw)
    except ValueError:
        return None


def main_bank() -> str:
    """The card the app centres on: C6 when configured, otherwise Itaú."""
    banks = db.card_banks()
    for preferred in ("C6", "Itaú"):
        if preferred in banks:
            return preferred
    return banks[0] if banks else "Itaú"


def statement_month_for(month: str, today: date | None = None) -> str:
    """Maps a calendar month to the card statement that holds its bills.

    The Summary page is organised by calendar month (what you earn and spend in
    December), while the card bill for those purchases closes in January.
    """
    today = today or date.today()
    current_month = commitments.this_month(today)
    anchor = statement.current_statement(today, bank=main_bank())
    return db.shift_month(anchor, db.months_between(current_month, month))


def components(month: str, transactions, installment_rows,
               subscription_rows, fixed_rows) -> dict:
    """The four totals shared by Summary and Overview."""
    # Negative rows are refunds/estornos; net them off the card total.
    card_cents = sum(tx["amount_cents"] for tx in transactions
                     if not tx["is_subscription"] and not tx["installment_id"])
    installments = commitments.installment_totals(installment_rows, month)
    subscriptions = commitments.subscription_totals(subscription_rows)
    fixed = commitments.fixed_totals(fixed_rows)
    committed = (installments["monthly_cents"] + subscriptions["monthly_cents"]
                 + fixed["monthly_cents"])
    return {
        "card_expenses_for_total": card_cents,
        "installments": installments,
        "subscriptions": subscriptions,
        "fixed": fixed,
        "committed_total": committed,
        "monthly_total": card_cents + committed,
    }


def month_view(month: str | None = None, today: date | None = None) -> dict:
    """Everything the snapshot needs about one month, in plain numbers.

    Card totals mirror the Summary page: purchases are net of refunds, and the
    open bill adds the installments due on that statement.
    """
    today = today or date.today()
    month = month or commitments.this_month(today)
    statement_month = statement_month_for(month, today)
    banks = db.card_banks()

    transactions: list = []
    for bank in banks:
        transactions.extend(
            db.list_transactions(statement=statement_month, bank=bank))

    installment_rows = db.list_installments()
    subscription_rows = db.list_subscriptions()
    fixed_rows = db.list_fixed_expenses(month)
    parts = components(month, transactions, installment_rows,
                       subscription_rows, fixed_rows)
    rollups = commitments.by_bank(installment_rows, subscription_rows,
                                  month=statement_month)

    subscription_by_bank: dict[str, int] = {}
    for row in subscription_rows:
        subscription_by_bank[row["bank"]] = (
            subscription_by_bank.get(row["bank"], 0) + row["monthly_cents"])

    # Every bank with any activity: a card bill, installments, or a
    # subscription. The card-only list misses the banks that never had
    # transactions imported, such as Mercado Pago and PicPay.
    all_banks: list[str] = list(banks)
    for row in installment_rows:
        if row["bank"] not in all_banks:
            all_banks.append(row["bank"])
    for bank in subscription_by_bank:
        if bank not in all_banks:
            all_banks.append(bank)

    cards = []
    for bank in all_banks:
        rows = [tx for tx in transactions if tx["bank"] == bank]
        purchases = sum(tx["amount_cents"] for tx in rows
                        if not tx["installment_id"])
        installments_cents = sum(
            rollup.monthly_cents for rollup in rollups
            if rollup.bank.casefold() == bank.casefold())
        subscriptions_cents = subscription_by_bank.get(bank, 0)
        if not (purchases or installments_cents or subscriptions_cents):
            continue
        cards.append({
            "bank": bank,
            "period": statement.period_label(statement_month, bank=bank),
            "purchases_cents": purchases,
            "installments_cents": installments_cents,
            "subscriptions_cents": subscriptions_cents,
            "total_cents": purchases + installments_cents,
            "count": sum(1 for tx in rows
                         if tx["amount_cents"] > 0 and not tx["is_subscription"]
                         and not tx["installment_id"]),
        })
    # Biggest bill first, then the biggest subscription-only bank.
    cards.sort(key=lambda card: (-card["total_cents"],
                                 -card["subscriptions_cents"],
                                 card["bank"].casefold()))

    category_totals: dict[str, int] = {}
    for tx in transactions:
        if tx["is_subscription"] or tx["installment_id"]:
            continue
        category_totals[tx["category"]] = (
            category_totals.get(tx["category"], 0) + tx["amount_cents"])
    top_categories = sorted(
        ({"category": name, "total_cents": value}
         for name, value in category_totals.items()),
        key=lambda row: row["total_cents"], reverse=True)[:3]

    next_month = db.shift_month(month, 1)
    next_installments = commitments.installment_totals(installment_rows,
                                                       next_month)

    # Six upcoming months for the little column chart in the Telegram graphic.
    installment_months = []
    for offset in range(1, 7):
        ahead = db.shift_month(month, offset)
        ahead_totals = commitments.installment_totals(installment_rows, ahead)
        installment_months.append({
            "month": ahead,
            "cents": ahead_totals["monthly_cents"],
            # What is still owed after that month's bill is paid.
            "pending_cents": ahead_totals["pending_cents"],
        })
    installments_pending_cents = commitments.installment_totals(
        installment_rows, month)["pending_cents"]

    income_cents = _setting_cents(INCOME_KEY)
    savings_cents = _setting_cents(SAVINGS_KEY)
    monthly_total = parts["monthly_total"]
    free_cents = (income_cents - monthly_total
                  if income_cents is not None else None)

    last_import = db.latest_import_at()
    days_stale = None
    if last_import:
        try:
            imported_on = date.fromisoformat(last_import[:10])
        except ValueError:
            imported_on = None
        if imported_on is not None:
            days_stale = max(0, (today - imported_on).days)

    return {
        "month": month,
        "today": today.isoformat(),
        "statement_month": statement_month,
        "cards": cards,
        "components": parts,
        "income_cents": income_cents,
        "savings_cents": savings_cents,
        "free_cents": free_cents,
        "installment_months": installment_months,
        "installments_pending_cents": installments_pending_cents,
        "next_month_installments_cents": next_installments["monthly_cents"],
        "next_month_installments_count": next_installments["due_count"],
        "top_categories": top_categories,
        "transaction_count": db.count_transactions(),
        "last_import_at": last_import,
        "days_stale": days_stale,
    }


# --------------------------------------------------------------------------
# Card bills and due dates
# --------------------------------------------------------------------------

OVERDUE_WINDOW_DAYS = 45


def subscription_bill_total(bank: str, statement_month: str) -> int:
    """Subscriptions billed on the main card that are not already statement rows.

    Only the main card adds its active subscriptions to the bill total. A
    subscription already covered by a statement charge (linked through
    `subscription_id`) is not added twice.
    """
    if bank.casefold() != main_bank().casefold():
        return 0
    # Only the current and future bills carry the recurring subscriptions; adding
    # them to every past statement would invent overdue bills for old months.
    if statement_month < statement.current_statement(date.today(), bank=bank):
        return 0
    linked = {
        int(tx["subscription_id"])
        for tx in db.list_transactions(statement=statement_month, bank=bank)
        if tx["is_subscription"] and tx["subscription_id"]
    }
    total = 0
    for row in db.list_subscriptions():
        if (row["bank"].casefold() == bank.casefold() and row["active"]
                and int(row["id"]) not in linked):
            total += int(row["monthly_cents"])
    return total


def bill_total(bank: str, statement_month: str) -> int:
    """What one card bill charges: purchases, installments and (for the main
    card) subscriptions not already appearing as statement rows."""
    purchases = sum(tx["amount_cents"] for tx in
                    db.list_transactions(statement=statement_month, bank=bank)
                    if not tx["installment_id"])
    installment_rows = db.list_installments()
    rollups = commitments.by_bank(installment_rows, (), month=statement_month)
    installments = sum(rollup.monthly_cents for rollup in rollups
                       if rollup.bank.casefold() == bank.casefold())
    subscriptions = subscription_bill_total(bank, statement_month)
    return purchases + installments + subscriptions


SHOWN_PER_BANK = 1


def bill_reminders(today: date | None = None) -> list[dict]:
    """The next card bills to pay, oldest first.

    For each card: only its next unpaid bill with a total, due within the last
    45 days or later. Paid bills are dropped, so this stays one line per card.
    """
    today = today or date.today()
    reminders: list[dict] = []
    for bank in db.card_banks():
        if statement.due_day(bank) is None:
            continue
        current = statement.current_statement(today, bank=bank)
        shown: list[dict] = []
        for offset in range(-2, 5):
            label = db.shift_month(current, offset)
            due = statement.due_date(label, bank)
            if due is None:
                continue
            days_left = (due - today).days
            if days_left < -OVERDUE_WINDOW_DAYS:
                continue
            if db.bill_paid(bank, label) is not None:
                continue
            total = bill_total(bank, label)
            if total == 0:
                continue
            if days_left < 0:
                status = "overdue"
            elif days_left == 0:
                status = "today"
            else:
                status = "upcoming"
            shown.append({
                "bank": bank,
                "statement": label,
                "due": due.isoformat(),
                "days_left": days_left,
                "total_cents": total,
                "status": status,
                "period": statement.period_label(label, bank=bank),
            })
        shown.sort(key=lambda row: row["due"])
        reminders.extend(shown[:SHOWN_PER_BANK])
    reminders.sort(key=lambda row: (row["due"], row["bank"].casefold()))
    return reminders


# --------------------------------------------------------------------------
# Verbas (allowances)
# --------------------------------------------------------------------------

def verba_statement_totals(transactions, verba_names: dict[int, str]) -> dict:
    """How much of the selected bill is labelled with each Férias.

    Uses the same non-installment rows as the Spending total and category
    table, so the amount is a subset of the bill and a linked installment plan
    is never counted twice. Returns zero rows when there is no holiday spending.
    """
    grouped: dict[int, dict] = {}
    for tx in transactions:
        if not tx["verba_id"] or tx["installment_id"]:
            continue
        verba_id = int(tx["verba_id"])
        entry = grouped.setdefault(verba_id, {
            "id": verba_id,
            "name": verba_names.get(verba_id, "Férias"),
            "n": 0,
            "total_cents": 0,
        })
        entry["n"] += 1
        entry["total_cents"] += int(tx["amount_cents"])
    rows = sorted(grouped.values(),
                  key=lambda row: (-row["total_cents"], row["name"].casefold()))
    return {
        "rows": rows,
        "count": sum(row["n"] for row in rows),
        "total_cents": sum(row["total_cents"] for row in rows),
    }


def verba_cards(today: date | None = None) -> list[dict]:
    """Active verbas for the card on Summary and Spending: today inside the dates."""
    today = today or date.today()
    cards: list[dict] = []
    for row in db.list_verbas():
        if row["start_date"] > today.isoformat() or row["end_date"] < today.isoformat():
            continue
        amount = int(row["amount_cents"])
        spent = int(row["spent_cents"])
        remaining = amount - spent
        days_left = max(1, (date.fromisoformat(row["end_date"]) - today).days + 1)
        cards.append({
            "id": row["id"],
            "name": row["name"],
            "amount_cents": amount,
            "spent_cents": spent,
            "remaining_cents": remaining,
            "start_date": row["start_date"],
            "end_date": row["end_date"],
            "days_left": days_left,
            "per_day_cents": max(0, remaining) // days_left,
            "over": remaining < 0,
        })
    return cards
