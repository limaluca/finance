"""Money-flow data and Sankey geometry for the Overview page.

The diagram follows the same numbers as the Overview:
income -> spending + monthly leftover -> spending categories and commitments.
When income is not configured, the flow starts from the month's spending total.
"""

from collections import defaultdict

from . import i18n, parsing

CATEGORY_LIMIT = 6
FLOW_WIDTH = 960
FLOW_TOP = 18
FLOW_BASE = 310.0
FLOW_GAP = 18.0
BRANCH_GAP = 8.0
BRANCH_MIN_HEIGHT = 28.0

SOURCE_X, SOURCE_W = 20.0, 140.0
MIDDLE_X, MIDDLE_W = 300.0, 170.0
BRANCH_BAND_X, BRANCH_BAND_W = 900.0, 10.0
BRANCH_LABEL_X = 884.0


def _money(cents: int) -> str:
    return parsing.format_cents(cents)


def _percent(part: int, whole: int) -> str:
    if not whole:
        return "0%"
    return f"{round(part * 100 / whole)}%"


def _scaled_categories(card_cents: int, transactions) -> list[dict]:
    """Card spending split by category, scaled to match the card total."""
    grouped: dict[str, int] = defaultdict(int)
    for tx in transactions:
        if tx["installment_id"] or tx["is_subscription"]:
            continue
        grouped[tx["category"]] += int(tx["amount_cents"])
    positive = [(category, amount) for category, amount in grouped.items()
                if amount > 0]
    positive.sort(key=lambda item: (-item[1], item[0]))
    if card_cents <= 0 or not positive:
        return []
    positive_total = sum(amount for _, amount in positive)
    top = positive[:CATEGORY_LIMIT]
    rest = positive_total - sum(amount for _, amount in top)
    raw = [{"label": i18n.category_label(category), "cents": amount,
            "category": category} for category, amount in top]
    if rest > 0:
        raw.append({"label": "Outros (cartão)", "cents": rest, "category": None})
    # Refunds can make the net card total lower than the positive categories.
    # Scale the branches proportionally so they still add up to the bill total.
    if positive_total != card_cents:
        running = 0
        for index, row in enumerate(raw):
            if index == len(raw) - 1:
                row["cents"] = max(0, card_cents - running)
            else:
                row["cents"] = round(row["cents"] * card_cents / positive_total)
                running += row["cents"]
    return [row for row in raw if row["cents"] > 0]


def _ribbon_path(x0: float, y0: float, x1: float, y1: float,
                 height: float) -> str:
    control = (x0 + x1) / 2
    return (
        f"M {x0:.1f} {y0:.1f} "
        f"C {control:.1f} {y0:.1f}, {control:.1f} {y1:.1f}, {x1:.1f} {y1:.1f} "
        f"L {x1:.1f} {y1 + height:.1f} "
        f"C {control:.1f} {y1 + height:.1f}, {control:.1f} {y0 + height:.1f}, "
        f"{x0:.1f} {y0 + height:.1f} Z"
    )


def build_flow(parts: dict, transactions, income_cents: int | None) -> dict:
    """Returns the labels and SVG geometry for the Overview money flow."""
    card_cents = max(0, int(parts["card_expenses_for_total"]))
    installment_cents = max(0, int(parts["installments"]["monthly_cents"]))
    subscription_cents = max(0, int(parts["subscriptions"]["monthly_cents"]))
    fixed_cents = max(0, int(parts["fixed"]["monthly_cents"]))
    expenses_cents = (card_cents + installment_cents + subscription_cents
                      + fixed_cents)

    branches: list[dict] = _scaled_categories(card_cents, transactions)
    if card_cents > 0 and not branches:
        branches.append({"label": "Gastos no cartão", "cents": card_cents,
                         "category": None})
    if installment_cents > 0:
        branches.append({"label": "Parcelas", "cents": installment_cents,
                         "category": None})
    if subscription_cents > 0:
        branches.append({"label": "Assinaturas", "cents": subscription_cents,
                         "category": None})
    if fixed_cents > 0:
        branches.append({"label": "Despesas fixas", "cents": fixed_cents,
                         "category": None})

    has_income = bool(income_cents and income_cents > 0)
    if not has_income and expenses_cents <= 0:
        return {"empty": True, "has_income": False}

    if has_income:
        source_cents = int(income_cents)
        over_cents = max(0, expenses_cents - source_cents)
        saved_cents = max(0, source_cents - expenses_cents) if not over_cents else 0
        source_label = "Renda"
        source_flow_cents = source_cents if not over_cents else expenses_cents
        source_percent = 100
    else:
        source_cents = expenses_cents
        over_cents = 0
        saved_cents = 0
        source_label = "Total do mês"
        source_flow_cents = expenses_cents
        source_percent = 100

    if expenses_cents <= 0:
        # Income exists but there is nothing spent this month.
        return {
            "empty": False,
            "has_income": has_income,
            "only_income": True,
            "source": {
                "label": source_label,
                "amount_cents": source_cents,
                "amount_text": _money(source_cents),
                "percent_text": "100%",
                "x": SOURCE_X, "y": FLOW_TOP, "w": SOURCE_W,
                "h": 120.0, "text_y": FLOW_TOP + 34,
            },
            "expenses": None,
            "saved": None,
            "branches": [],
            "ribbons": [],
            "width": FLOW_WIDTH,
            "height": FLOW_TOP * 2 + 120,
            "over_cents": 0,
            "over_text": "",
            "expense_percent": "0%",
            "saved_percent": "0%",
        }

    # Branch heights: scale against the expense total, with enough room for text.
    for branch in branches:
        weight = branch["cents"] / expenses_cents
        branch["height"] = max(BRANCH_MIN_HEIGHT, FLOW_BASE * weight)
        branch["amount_text"] = _money(branch["cents"])
        branch["percent_text"] = _percent(branch["cents"], expenses_cents)
    expenses_h = max(56.0, sum(branch["height"] for branch in branches))
    expenses_y = FLOW_TOP
    # Keep the savings band readable without letting a tiny expense month grow
    # an absurdly tall canvas when most of the income was left over.
    saved_h = (max(32.0, min(expenses_h * saved_cents / expenses_cents, 360.0))
               if saved_cents > 0 else 0.0)
    saved_y = expenses_y + expenses_h + FLOW_GAP
    source_h = expenses_h + saved_h

    ribbons = []
    if expenses_cents > 0 and source_flow_cents > 0:
        ribbons.append({
            "kind": "expense",
            "path": _ribbon_path(SOURCE_X + SOURCE_W, FLOW_TOP,
                                 MIDDLE_X, expenses_y, expenses_h),
            "inline": "",
        })
    if saved_cents > 0 and source_flow_cents > 0:
        ribbons.append({
            "kind": "saved",
            "path": _ribbon_path(SOURCE_X + SOURCE_W,
                                 FLOW_TOP + expenses_h,
                                 MIDDLE_X, saved_y, saved_h),
            "inline": "",
        })

    branch_cursor_y = FLOW_TOP
    branch_source_y = FLOW_TOP
    for index, branch in enumerate(branches):
        branch_y = branch_cursor_y
        branch.update({
            "band_x": BRANCH_BAND_X, "band_w": BRANCH_BAND_W,
            "label_x": BRANCH_LABEL_X, "y": branch_y,
            "center_y": branch_y + branch["height"] / 2,
            "color_index": index % 10,
        })
        branch_cursor_y += branch["height"] + BRANCH_GAP
        ribbons.append({
            "kind": "branch",
            "path": _ribbon_path(MIDDLE_X + MIDDLE_W, branch_source_y,
                                 BRANCH_BAND_X, branch_y, branch["height"]),
            "inline": f"--flow-branch-color: var(--flow-branch-{branch['color_index']});",
        })
        branch_source_y += branch["height"]

    height = max(source_h, saved_y + saved_h if saved_h > 0 else source_h,
                 branch_cursor_y - BRANCH_GAP) + FLOW_TOP * 2

    return {
        "empty": False,
        "has_income": has_income,
        "only_income": False,
        "source": {
            "label": source_label,
            "amount_cents": source_cents,
            "amount_text": _money(source_cents),
            "percent_text": f"{source_percent}%",
            "x": SOURCE_X, "y": FLOW_TOP, "w": SOURCE_W,
            "h": source_h, "text_y": FLOW_TOP + source_h / 2,
        },
        "expenses": {
            "label": "Despesas",
            "amount_cents": expenses_cents,
            "amount_text": _money(expenses_cents),
            "percent_text": _percent(expenses_cents, source_flow_cents),
            "x": MIDDLE_X, "y": expenses_y, "w": MIDDLE_W,
            "h": expenses_h, "text_y": expenses_y + expenses_h / 2,
        },
        "saved": ({
            "label": "Sobra do mês",
            "amount_cents": saved_cents,
            "amount_text": _money(saved_cents),
            "percent_text": _percent(saved_cents, source_flow_cents),
            "x": MIDDLE_X, "y": saved_y, "w": MIDDLE_W,
            "h": saved_h, "text_y": saved_y + saved_h / 2,
        } if saved_cents > 0 else None),
        "branches": branches,
        "ribbons": ribbons,
        "width": FLOW_WIDTH,
        "height": height,
        "over_cents": over_cents,
        "over_text": _money(over_cents) if over_cents else "",
        "expense_percent": _percent(expenses_cents, source_flow_cents),
        "saved_percent": _percent(saved_cents, source_flow_cents),
    }
