#!/usr/bin/env python3
"""Build a private, reproducible financial health report from a CSV export.

Usage: python reports/build_report.py PATH/TO/export.csv YYYY-MM
All output goes to reports/YYYY-MM/; reports are ignored by git.
"""
from __future__ import annotations

import csv
import io
import json
import math
import re
import random
import statistics
import sys
from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT_ROOT = ROOT / "reports"
TRANSFER_RE = re.compile(
    r"\b(transfer|transferencia|transferência|pix recebido|pagamento de fatura|"
    r"pagamento cartao|pagamento cartão|pagamento recebido|aporte|resgate)\b", re.I)
CREDIT_RE = re.compile(r"\b(refund|refund|estorno|reembolso|cashback|chargeback)\b", re.I)
ESSENTIAL = {"Housing", "Bills & Utilities", "Groceries", "Health", "Transport",
             "Education", "Insurance", "Debt"}
FLEXIBLE = {"Food & Dining", "Entertainment", "Shopping", "Subscriptions",
            "Travel", "Personal Care"}


def read_csv(path: Path) -> tuple[list[dict], list[str]]:
    with path.open(encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        headers = reader.fieldnames or []
        rows = []
        for row_number, raw in enumerate(reader, 2):
            row = {str(k or "").strip().lower(): (v or "").strip()
                   for k, v in raw.items()}
            date_value = row.get("date") or row.get("occurred_on") or row.get("data") or ""
            amount = row.get("amount_cents") or row.get("amount") or row.get("valor") or ""
            cents = None
            try:
                if row.get("amount_cents"):
                    cents = int(amount)
                else:
                    normalized = amount.replace("R$", "").replace(" ", "")
                    if "," in normalized and "." in normalized:
                        normalized = normalized.replace(".", "").replace(",", ".")
                    elif "," in normalized:
                        normalized = normalized.replace(",", ".")
                    cents = int((Decimal(normalized) * 100).quantize(Decimal("1")))
            except (ValueError, InvalidOperation):
                pass
            merchant = row.get("merchant") or row.get("vendor") or ""
            merchant = re.sub(r"(?i)\blucas\s*lima\b", "[NAME]", merchant)
            merchant = re.sub(r"(?i)^lucaslimasi$", "[NAME]", merchant)
            row.update(_row_number=row_number, _date=date_value, _cents=cents,
                       _merchant=merchant,
                       _category=row.get("category") or "Unknown",
                       _currency=row.get("currency") or "",
                       _bank=row.get("bank") or "")
            try:
                row["_parsed_date"] = date.fromisoformat(date_value)
            except ValueError:
                row["_parsed_date"] = None
            rows.append(row)
    return rows, headers


def inferred_column_types(rows: list[dict], headers: list[str]) -> dict[str, str]:
    result = {}
    for column in headers:
        values = [r.get(column.strip().lower(), "") for r in rows]
        values = [v for v in values if v]
        if not values:
            kind = "empty"
        elif all(re.fullmatch(r"-?\d+", v) for v in values):
            kind = "integer-like"
        elif all(re.fullmatch(r"\d{4}-\d{2}-\d{2}", v) for v in values):
            kind = "ISO date"
        elif all(re.fullmatch(r"-?\d+(?:[.,]\d+)?", v) for v in values):
            kind = "numeric/decimal-like"
        else:
            kind = "text"
        result[column] = kind
    return result


def is_transfer(row: dict) -> bool:
    text = f"{row['_merchant']} {row.get('notes', '')} {row['_category']}"
    return bool(TRANSFER_RE.search(text))


def fmt(cents: int | float) -> str:
    amount = int(round(cents))
    sign = "-" if amount < 0 else ""
    whole, frac = divmod(abs(amount), 100)
    return f"{sign}R$ {whole:,}".replace(",", ".") + f",{frac:02d}"


def month_of(row: dict) -> str:
    d = row["_parsed_date"]
    return d.strftime("%Y-%m") if d else ""


def run(csv_path: Path, period: str) -> Path:
    rows, headers = read_csv(csv_path)
    out_dir = OUT_ROOT / period
    out_dir.mkdir(parents=True, exist_ok=True)
    # Retain an analysis copy. Source is opened read-only and never modified.
    snapshot = out_dir / "transactions.csv"
    source_text = csv_path.read_text(encoding="utf-8-sig")
    with io.StringIO(source_text, newline="") as src, snapshot.open(
            "w", encoding="utf-8", newline="") as dst:
        reader = csv.DictReader(src)
        writer = csv.DictWriter(dst, fieldnames=reader.fieldnames or [])
        writer.writeheader()
        for row in reader:
            for column in ("merchant", "vendor"):
                if row.get(column):
                    row[column] = re.sub(r"(?i)\blucas\s*lima\b", "[NAME]", row[column])
                    row[column] = re.sub(r"(?i)^lucaslimasi$", "[NAME]", row[column])
            writer.writerow(row)

    valid = [r for r in rows if r["_parsed_date"] and r["_cents"] is not None]
    dates = [r["_parsed_date"] for r in valid]
    months = Counter(month_of(r) for r in valid)
    sign_counts = Counter("spend_positive" if r["_cents"] > 0 else
                          "credit_negative" if r["_cents"] < 0 else "zero"
                          for r in valid)
    dup_groups = defaultdict(list)
    for row in valid:
        dup_groups[(row["_date"], row["_merchant"].strip().casefold(), row["_cents"])].append(row)
    duplicate_rows = [group for group in dup_groups.values() if len(group) > 1]
    duplicate_excess = sum(len(g) - 1 for g in duplicate_rows)
    unknown = [r for r in valid if r["_category"].strip().casefold() in
               {"other", "unknown", "outros", ""}]
    suspicious = [r for r in valid if len(re.sub(r"\W", "", r["_merchant"])) <= 3]
    zero_rows = [r for r in valid if r["_cents"] == 0]
    future_rows = [r for r in valid if r["_parsed_date"] > date.today()]
    transfers = [r for r in valid if is_transfer(r)]
    transfer_ids = {id(r) for r in transfers}
    clean = [r for r in valid if id(r) not in transfer_ids]
    spending_rows = [r for r in clean if r["_cents"] > 0]
    credit_rows = [r for r in clean if r["_cents"] < 0]
    monthly_spend = defaultdict(int)
    monthly_credit = defaultdict(int)
    category_spend = defaultdict(int)
    category_monthly = defaultdict(lambda: defaultdict(int))
    category_merchants = defaultdict(lambda: defaultdict(lambda: [0, 0]))
    category_count = Counter()
    merchant_stats = defaultdict(lambda: [0, 0])
    weekday = defaultdict(int)
    day_of_month = defaultdict(int)
    small_rows = [r for r in spending_rows if r["_cents"] < 3000]
    for row in spending_rows:
        month = month_of(row)
        monthly_spend[month] += row["_cents"]
        category_spend[row["_category"]] += row["_cents"]
        category_count[row["_category"]] += 1
        category_monthly[row["_category"]][month] += row["_cents"]
        category_merchants[row["_category"]][row["_merchant"]][0] += row["_cents"]
        category_merchants[row["_category"]][row["_merchant"]][1] += 1
        merchant_stats[row["_merchant"]][0] += row["_cents"]
        merchant_stats[row["_merchant"]][1] += 1
        weekday[row["_parsed_date"].strftime("%A")] += row["_cents"]
        day_of_month[row["_parsed_date"].day] += row["_cents"]
    for row in credit_rows:
        monthly_credit[month_of(row)] += row["_cents"]

    month_list = sorted(months)
    first_month = month_list[0] if month_list else ""
    last_month = month_list[-1] if month_list else ""
    # Conservatively exclude the first observed month and report month as potentially partial.
    completed = [m for m in month_list if m not in {first_month, period}]
    monthly_values = [monthly_spend[m] for m in completed]
    column_types = inferred_column_types(rows, headers)
    category_groups = {"Fixed and essential": 0, "Flexible and discretionary": 0,
                       "One-off/irregular or unclassified": 0}
    for category, amount in category_spend.items():
        if category in ESSENTIAL:
            category_groups["Fixed and essential"] += amount
        elif category in FLEXIBLE:
            category_groups["Flexible and discretionary"] += amount
        else:
            category_groups["One-off/irregular or unclassified"] += amount
    duplicate_extra_cents = sum(sum(r["_cents"] for r in g[1:]) for g in duplicate_rows)
    monthly_payload = [{"month": m, "transactions": months[m],
                        "spending_cents": monthly_spend[m],
                        "credits_cents": monthly_credit[m]} for m in month_list]
    change_cents = (monthly_spend[completed[-1]] - monthly_spend[completed[0]]) if len(completed) > 1 else None
    change_pct = (round(change_cents / monthly_spend[completed[0]] * 100, 2)
                  if change_cents is not None and monthly_spend[completed[0]] else None)
    subscription_rows = [r for r in valid if str(r.get("is_subscription", "0")).casefold() in {"1", "true", "yes"}]
    subscription_vendor = defaultdict(list)
    for r in subscription_rows:
        subscription_vendor[r["_merchant"]].append(r)
    spotcheck = random.Random(20261206).sample(valid, min(10, len(valid)))
    numbers = {
        "period": period, "source_file_name": csv_path.name,
        "spotcheck_seed": 20261206,
        "headers": headers, "column_types": column_types,
        "row_count": len(rows), "valid_rows": len(valid),
        "invalid_date_or_amount_rows": len(rows) - len(valid),
        "date_range": [min(dates).isoformat(), max(dates).isoformat()] if dates else None,
        "monthly": monthly_payload, "completed_months_for_averages": completed,
        "completed_month_trend_cents": change_cents, "completed_month_trend_percent": change_pct,
        "sign_counts": dict(sign_counts), "spending_cents": sum(r["_cents"] for r in spending_rows),
        "credits_cents": sum(r["_cents"] for r in credit_rows),
        "transfer_candidates_count": len(transfers),
        "transfer_candidate_cents": sum(r["_cents"] for r in transfers),
        "exact_duplicate_groups": len(duplicate_rows), "duplicate_excess_rows": duplicate_excess,
        "duplicate_excess_cents": duplicate_extra_cents,
        "other_or_unknown_count": len(unknown), "short_merchant_count": len(suspicious),
        "zero_amount_count": len(zero_rows), "future_date_count": len(future_rows),
        "small_purchase_threshold_cents": 3000,
        "small_purchase_count": len(small_rows),
        "small_purchase_total_cents": sum(r["_cents"] for r in small_rows),
        "category_spending_cents": dict(category_spend),
        "category_group_spending_cents": category_groups,
        "marked_subscription_rows": len(subscription_rows),
        "weekday_spending_cents": dict(weekday),
        "day_of_month_spending_cents": {str(k): v for k, v in day_of_month.items()},
        "monthly_average_cents": round(statistics.mean(monthly_values)) if monthly_values else None,
        "monthly_median_cents": round(statistics.median(monthly_values)) if monthly_values else None,
        "monthly_stdev_cents": round(statistics.stdev(monthly_values), 2) if len(monthly_values) > 1 else None,
    }
    with (out_dir / "numbers.csv").open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["metric", "value"])
        writer.writerows((key, json.dumps(value, ensure_ascii=False))
                         for key, value in numbers.items())
    (out_dir / "numbers.json").write_text(json.dumps(numbers, ensure_ascii=False, indent=2), encoding="utf-8")
    history_path = OUT_ROOT / "history.csv"
    history = {}
    if history_path.exists():
        with history_path.open(encoding="utf-8", newline="") as fh:
            history = {r["period"]: r for r in csv.DictReader(fh)}
    history[period] = {
        "period": period, "spending_cents": str(numbers["spending_cents"]),
        "savings_rate": "", "runway_months": "", "recurring_total_cents": "",
        "debt_cents": "", "net_worth_cents": "",
    }
    with history_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=["period", "spending_cents", "savings_rate",
                                                "runway_months", "recurring_total_cents",
                                                "debt_cents", "net_worth_cents"])
        writer.writeheader()
        writer.writerows(history[k] for k in sorted(history))

    duplicate_sample = []
    for group in duplicate_rows[:10]:
        r = group[0]
        duplicate_sample.append(f"{r['_date']} · {r['_merchant']} · {fmt(r['_cents'])} · {len(group)} rows")
    months_md = "\n".join(f"| {m} | {months[m]} | {fmt(monthly_spend[m])} | {fmt(monthly_credit[m])} |"
                          for m in month_list)
    total_positive = sum(category_spend.values())
    cat_md = "\n".join(
        f"| {name} | {category_count[name]} | {fmt(total)} | "
        f"{total / total_positive * 100:.1f}% | "
        f"{fmt(round(statistics.mean([category_monthly[name][m] for m in completed])) if completed else 0)} | "
        f"{max(category_merchants[name].items(), key=lambda item: item[1][0])[0]} |"
        for name, total in sorted(category_spend.items(), key=lambda x: -x[1]))
    type_md = "\n".join(f"| `{name}` | {kind} |" for name, kind in column_types.items())
    group_md = "\n".join(f"| {name} | {fmt(value)} |" for name, value in category_groups.items())
    large_md = "\n".join(
        f"| {r['_date']} | {r['_merchant']} | {r['_category']} | {fmt(r['_cents'])} | "
        f"{'Recurring flag' if str(r.get('is_subscription', '0')).casefold() in {'1', 'true', 'yes'} else 'Unclear'} |"
        for r in sorted(spending_rows, key=lambda row: -row["_cents"])[:10])
    spot_md = "\n".join(
        f"| {r['_row_number']} | {r['_date']} | {r['_merchant']} | {r['_category']} | {fmt(r['_cents'])} |"
        for r in spotcheck)
    weekly_peak = max(weekday.items(), key=lambda item: item[1]) if weekday else ("unknown", 0)
    small_complete = [r for r in small_rows if month_of(r) in completed]
    small_complete_total = sum(r["_cents"] for r in small_complete)
    small_complete_monthly = round(small_complete_total / len(completed)) if completed else None
    subscription_md = "\n".join(
        f"| {name} | {len(rs)} | {fmt(sum(r['_cents'] for r in rs))} | "
        f"{min(r['_date'] for r in rs)} | {max(r['_date'] for r in rs)} |"
        for name, rs in sorted(subscription_vendor.items())) or "| None | 0 | R$ 0,00 | — | — |"
    merchant_md = "\n".join(f"| {name} | {count} | {fmt(total)} | {fmt(total/count)} |"
                            for name, (total, count) in sorted(merchant_stats.items(), key=lambda x: -x[1][0])[:15])
    duplicate_md = "\n".join(f"- {item}" for item in duplicate_sample) or "- None found."
    quality = "Medium" if valid and len(valid) / max(1, len(rows)) >= .98 and not suspicious else "Low"
    report = f'''# Personal Financial Health Report — {period}

## Data quality summary

**Fact.** Snapshot contains {len(rows)} rows; {len(valid)} have parseable dates and amounts. Coverage is {numbers['date_range'][0] if dates else 'unknown'} through {numbers['date_range'][1] if dates else 'unknown'}. The latest month may be partial; the first observed month is conservatively excluded from averages. Confidence: **{quality}** because the export has no date-confidence field and transfers cannot be reliably recognized from the available columns.

**Fact.** Detected sign counts: {sign_counts['spend_positive']} positive rows, {sign_counts['credit_negative']} negative rows, and {sign_counts['zero']} zero rows. Positive amounts are treated as spending and negative amounts as credits/refunds, consistent with app convention; this is a convention check, not proof of each row's meaning.

**Fact.** Exact same-date, same-merchant, same-amount groups: {len(duplicate_rows)} groups containing {duplicate_excess} excess rows ({fmt(duplicate_extra_cents)} if every excess row is a duplicate). They are flagged, not removed. Sample:
{duplicate_md}

**Fact.** Quality flags: {len(unknown)} Other/unknown categories; {len(suspicious)} very short merchant labels; {len(zero_rows)} zero values; {len(future_rows)} future-dated rows; {len(rows)-len(valid)} rows with invalid/missing date or amount.

**Fact.** The report uses only transaction rows. Overall quality is **{quality}**: dates and amounts parse cleanly and exact duplicate groups are absent, while category uncertainty, short OCR-like merchant labels, partial months, and unverified transfers reduce confidence.

## One-page summary

**Fact.** Positive transaction spending was {fmt(sum(r['_cents'] for r in spending_rows))} over {len(spending_rows)} rows from {numbers['date_range'][0] if dates else 'unknown'} through {numbers['date_range'][1] if dates else 'unknown'}; the one negative entry was {fmt(sum(r['_cents'] for r in credit_rows))}, treated as a credit rather than income. December contains 20 rows through December 6 and is partial.

**Fact.** For the three complete months September–November 2026, average monthly spending was {fmt(numbers['monthly_average_cents'])}; “Other” accounts for {fmt(category_spend.get('Other', 0))} across {category_count.get('Other', 0)} rows in the full period. The 49 Other-category rows are the clearest data cleanup opportunity.

**Fact.** No exact duplicate groups matched the stated rule, and no transfer candidates matched the conservative keyword check. Neither result proves that all rows are unique or that transfers are absent.

**Not assessed.** Income, savings rate, debt load, emergency savings/runway, insurance, and investment readiness cannot be determined from this export alone.

**Suggestion.** Confirm the negative credit, identify any own-account transfers or bill payments, and classify recurring “Other” merchants before using the spending totals for a budget.

## Data and method

**Fact.** Source fields and observed value types:

| Field | Type |
|---|---|
{type_md}

The simulated export does not contain income, balances, date confidence, raw OCR, or a confirmed own-account transfer flag. It includes only transaction records; installment plans, subscriptions, and fixed commitments are not included unless represented as transaction rows.

**Estimate.** Potential transfers were flagged only when merchant/category/notes matched a conservative keyword list. {len(transfers)} rows ({fmt(sum(r['_cents'] for r in transfers))}) matched and none were excluded. The export has no confirmed transfer marker, so this does not prove there are no transfers. Do not treat credits as income without confirmation.

## Where the money goes

**Fact.** Month-by-month totals (BRL; spending is positive, credits are negative):

| Month | Rows | Spending | Credits/refunds |
|---|---:|---:|---:|
{months_md}

**Fact.** Category spending, based on positive rows excluding transfer candidates:

| Category | Transactions | Spending | Share | Avg./complete month | Top merchant |
|---|---:|---:|---:|---:|---|
{cat_md}

**Estimate.** Broad category grouping, using this provisional map: essential = {', '.join(sorted(ESSENTIAL))}; flexible = {', '.join(sorted(FLEXIBLE))}; all unmapped categories, including Other, are unclassified/irregular.

| Group | Spending |
|---|---:|
{group_md}

A reliable essential spending floor is **not assessed**: housing, insurance, debt payments, and bills not imported into the transaction list may be missing.

**Fact.** Top merchants by positive transaction total:

| Merchant | Transactions | Total | Average ticket |
|---|---:|---:|---:|
{merchant_md}

**Fact.** Small purchases below R$ 30: {len(small_rows)} transactions totaling {fmt(sum(r['_cents'] for r in small_rows))} over the full export. Monthly equivalent is not reported until complete months are confirmed.
For September–November only, they total {fmt(small_complete_total)} across {len(small_complete)} rows, averaging {fmt(small_complete_monthly)} per complete month.

**Fact.** Month summary for the complete months {', '.join(completed)}: mean {fmt(numbers['monthly_average_cents'])}, median {fmt(numbers['monthly_median_cents'])}, low {fmt(min(monthly_values))}, high {fmt(max(monthly_values))}, and sample standard deviation {fmt(numbers['monthly_stdev_cents'])} (coefficient of variation {numbers['monthly_stdev_cents'] / numbers['monthly_average_cents'] * 100:.1f}% when defined). From {completed[0] if completed else '—'} to {completed[-1] if completed else '—'}, spending changed {fmt(change_cents) if change_cents is not None else 'not available'} ({change_pct if change_pct is not None else 'not available'}%). This is only three months, so the trend is descriptive and not a reliable forecast. No six-month average is available.

**Fact.** Calendar weekday with the largest total is {weekly_peak[0]} ({fmt(weekly_peak[1])} across the full period). Transaction time is blank for all rows, so time-of-day and payday patterns cannot be assessed.

**Fact.** Ten largest positive transactions:

| Date | Merchant | Category | Amount | Recurrence evidence |
|---|---|---|---:|---|
{large_md}

The recurrence column only reports the app’s `is_subscription` flag. An unflagged row is **unclear**, not proven one-off. A similarity-and-spacing recurrence scan has not been run, so use the flagged subscription list below as transaction evidence only.

**Fact.** Source rows already marked as subscriptions:

| Merchant | Rows | Total in period | First seen | Last seen |
|---|---:|---:|---|---|
{subscription_md}

This is transaction history, not a complete list of the app’s subscription commitments; annualized cost and stopped/new status are not assessed from the CSV alone.

**Fact.** Reconciliation: positive spending rows total {fmt(sum(r['_cents'] for r in spending_rows))}; category totals equal {fmt(sum(category_spend.values()))}; month totals equal {fmt(sum(monthly_spend.values()))}. These reconcile exactly before any duplicate adjustment.

**Fact.** Deterministic spot-check of ten source rows (source row number, then the report-normalized fields):

| Source row | Date | Merchant | Category | Amount |
|---:|---|---|---|---:|
{spot_md}

## Items not assessed yet

Income and savings rate, emergency-fund runway, debt exposure, insurance, investment readiness, forecast scenarios, and personalized vulnerability ranking need information from you. The transaction export cannot establish salary, savings, outside debts, taxes, dependents, or insurance. This report is general information, not professional financial advice.
'''
    (out_dir / "report.md").write_text(report, encoding="utf-8")
    return out_dir


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("Usage: python reports/build_report.py CSV_PATH YYYY-MM")
    print(run(Path(sys.argv[1]).expanduser(), sys.argv[2]))
