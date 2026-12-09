"""FastAPI application: upload screenshots, confirm what was read, save it."""

import asyncio
import calendar
import json
import os
import signal
import time
import uuid
from collections import defaultdict
from datetime import date
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import (FileResponse, HTMLResponse, JSONResponse,
                               RedirectResponse, Response)
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
# Starlette's multipart parser builds its own UploadFile, which is the *parent*
# of fastapi.UploadFile — checking against the subclass would never match.
from starlette.datastructures import UploadFile

from . import categorize as categorize_mod
from . import (budget, commitments, config, csv_io, db, dedupe, merchants, ocr,
               itau_parser, parsing, statement)

BASE_DIR = Path(__file__).resolve().parent

app = FastAPI(title="Finance Tracker", docs_url=None, redoc_url=None)
app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")

WEEKDAYS_SHORT = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
WEEKDAYS_LONG = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday",
                 "Saturday", "Sunday")

UPLOAD_TEMPLATES_SETTING = "enabled_upload_templates"
UPLOAD_TEMPLATES = {
    "itau": "Itaú card statement",
    "inter": "Inter screenshots (notifications and statement list)",
    "wallet": "Apple Wallet transaction list",
}
OVERVIEW_INCOME_KEY = "overview_monthly_income_cents"
OVERVIEW_SAVINGS_KEY = "overview_savings_cents"

# Inter rows only belong to the bill that holds the November expenses
# (Inter period 2026-10-23 .. 2026-11-22). Other statement lists hide them so
# the Itaú bill is not mixed with the other card; choosing Inter in the Bank
# filter still shows them explicitly.
INTER_VISIBLE_STATEMENT = "2026-12"


def parse_optional_positive_cents(raw: str) -> tuple[int | None, str | None]:
    """Blank clears an optional amount; nonblank values must be positive cents."""
    if not (raw or "").strip():
        return None, None
    amount = parsing.parse_money_input(raw)
    if amount is None or amount <= 0:
        return None, "Enter an amount greater than zero, or leave it blank to clear."
    return amount, None


def enabled_upload_templates() -> set[str]:
    stored = db.get_setting(UPLOAD_TEMPLATES_SETTING)
    if stored is None:
        return {"itau"}
    try:
        values = json.loads(stored)
    except (TypeError, json.JSONDecodeError):
        return {"itau"}
    return {value for value in values if value in UPLOAD_TEMPLATES}


def weekday_short(iso_date: str) -> str:
    try:
        return WEEKDAYS_SHORT[date.fromisoformat(iso_date).weekday()]
    except (ValueError, TypeError):
        return ""


def weekday_long(iso_date: str) -> str:
    try:
        return WEEKDAYS_LONG[date.fromisoformat(iso_date).weekday()]
    except (ValueError, TypeError):
        return ""


def month_title(year_month: str) -> str:
    """Format YYYY-MM as a readable month and year."""
    try:
        value = date.fromisoformat(year_month + "-01")
    except (ValueError, TypeError):
        return year_month or ""
    return f"{calendar.month_name[value.month]} - {value.year}"


def style_version() -> str:
    """Stamp for the stylesheet URL, so an edited style.css is never cached."""
    try:
        return str(int((BASE_DIR / "static/style.css").stat().st_mtime))
    except OSError:
        return "0"


templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))
templates.env.globals.update(
    money=parsing.format_cents,
    categories=categorize_mod.CATEGORIES,
    currency_symbol=config.currency_symbol,
    weekday=weekday_short,
    weekday_long=weekday_long,
    style_version=style_version,
    bill_month=statement.statement_for_date,
    month_title=month_title,
)


# --------------------------------------------------------------------------
# Idle shutdown
# --------------------------------------------------------------------------

# A personal app has no business holding a port all day. Every page view stamps
# the clock below; once it has been quiet for FINANCE_IDLE_TIMEOUT_MINUTES the
# process stops itself, and `finance` starts it again next time you need it.
_last_activity = time.monotonic()
_watchdog: asyncio.Task | None = None

# Paths that do not mean a human is using the app: the CLI's health poll and the
# stylesheet every page drags along with it.
_QUIET_PATHS = ("/health", "/static")


def _idle_seconds() -> float:
    return max(time.monotonic() - _last_activity, 0.0)


@app.middleware("http")
async def _stamp_activity(request: Request, call_next):
    global _last_activity
    if not request.url.path.startswith(_QUIET_PATHS):
        _last_activity = time.monotonic()
    return await call_next(request)


def _drop_pidfile() -> None:
    """Removes our own pidfile, so `finance status` does not report a dead server."""
    try:
        if config.PID_PATH.read_text().strip() == str(os.getpid()):
            config.PID_PATH.unlink()
    except OSError:
        pass


async def _idle_watchdog(timeout_seconds: float) -> None:
    # Checked on an interval rather than with a timer per request, so a busy
    # afternoon costs nothing.
    interval = min(60.0, max(timeout_seconds / 4, 5.0))
    while True:
        await asyncio.sleep(interval)
        if _idle_seconds() < timeout_seconds:
            continue
        print(f"No activity for {round(_idle_seconds() / 60)} minute(s)."
              " Stopping; run `finance` to start again.", flush=True)
        _drop_pidfile()
        # SIGTERM rather than exit(): uvicorn shuts the app down cleanly on it.
        signal.raise_signal(signal.SIGTERM)
        return


@app.on_event("startup")
async def _startup() -> None:
    config.ensure_dirs()
    db.init_db()

    global _last_activity, _watchdog
    _last_activity = time.monotonic()
    if config.IDLE_TIMEOUT_MINUTES > 0:
        # Held in a global: a bare create_task can be garbage collected mid-wait.
        _watchdog = asyncio.create_task(
            _idle_watchdog(config.IDLE_TIMEOUT_MINUTES * 60))


def _render(request: Request, template: str, **context) -> HTMLResponse:
    context.setdefault("notice", request.query_params.get("notice"))
    context.setdefault("error", request.query_params.get("error"))
    return templates.TemplateResponse(request, template, context)


def _redirect(path: str, notice: str | None = None, error: str | None = None):
    from urllib.parse import quote_plus
    params = []
    if notice:
        params.append(f"notice={quote_plus(notice)}")
    if error:
        params.append(f"error={quote_plus(error)}")
    if params:
        path = f"{path}{'&' if '?' in path else '?'}{'&'.join(params)}"
    return RedirectResponse(path, status_code=303)


def _all_categories() -> list[str]:
    """Every category that can be assigned, for the add and edit pickers."""
    return sorted(set(categorize_mod.CATEGORIES) | set(db.known_categories()))


def _sort_links(filters: dict, sort: str, direction: str) -> dict[str, dict]:
    """Header links for each sortable column.

    The first click on a column sorts ascending; clicking the same column again
    flips it. Active filters ride along so sorting never drops them.
    """
    from urllib.parse import urlencode

    links = {}
    for column in db.SORT_COLUMNS:
        active = column == sort
        next_direction = "desc" if active and direction == "asc" else "asc"
        query = {k: v for k, v in filters.items() if v}
        query.update(sort=column, dir=next_direction)
        links[column] = {
            "url": "/?" + urlencode(query),
            "active": active,
            "arrow": ("\u25b2" if direction == "asc" else "\u25bc") if active else "",
        }
    return links


# --------------------------------------------------------------------------
# Dashboard
# --------------------------------------------------------------------------


# How many rows the unfiltered list shows, and how many each "show more" adds.
PAGE_SIZE = 20


def _rows_to_show(request: Request, total: int) -> int:
    """How deep into the list the reader has asked to go."""
    try:
        asked = int(request.query_params.get("shown") or PAGE_SIZE)
    except ValueError:
        asked = PAGE_SIZE
    return max(PAGE_SIZE, min(asked, total))


def _statement_filter(request: Request) -> str | None:
    """Which bill month (YYYY-MM) the spending views are filtered to."""
    return (request.query_params.get("statement")
            or request.query_params.get("month") or None)


@app.get("/", response_class=HTMLResponse)
def dashboard(request: Request):
    requested_statement = _statement_filter(request)
    category = request.query_params.get("category") or None
    search = request.query_params.get("q") or None
    bank = request.query_params.get("bank") or None
    card_banks = db.card_banks()
    bank_filters = db.all_banks()
    if bank not in bank_filters:
        bank = None
    sort = request.query_params.get("sort") or db.DEFAULT_SORT
    if sort not in db.SORT_COLUMNS:
        sort = db.DEFAULT_SORT
    direction = "asc" if request.query_params.get("dir") == "asc" else "desc"

    today = date.today()
    month_end = today.replace(
        day=calendar.monthrange(today.year, today.month)[1]).isoformat()
    building = statement.current_statement(today, bank=bank or "Itaú")
    calendar_month = today.strftime("%Y-%m")
    selected_statement = requested_statement or building

    transactions = db.list_transactions(statement=selected_statement, category=category,
                                        search=search, sort=sort,
                                        direction=direction, bank=bank)
    # Inter rows belong to the November-expenses bill only. Hide them from every
    # other statement list, unless the Bank filter explicitly asks for Inter.
    hidden_inter_count = 0
    if bank != "Inter" and selected_statement != INTER_VISIBLE_STATEMENT:
        hidden_inter_count = sum(1 for tx in transactions if tx["bank"] == "Inter")
        transactions = [tx for tx in transactions if tx["bank"] != "Inter"]
    spending = sum(t["amount_cents"] for t in transactions if t["amount_cents"] > 0)
    credits = sum(t["amount_cents"] for t in transactions if t["amount_cents"] < 0)

    from urllib.parse import urlencode
    filters = {"statement": selected_statement, "category": category,
               "q": search, "bank": bank}
    export_query = urlencode({k: v for k, v in filters.items() if v})

    # A filtered list has already been narrowed by hand, so it is shown whole.
    # The unfiltered one is every purchase ever and gets shown a page at a time.
    filtered = any(filters.values())
    shown = len(transactions) if filtered else _rows_to_show(request, len(transactions))
    visible = transactions[:shown]

    def _at_depth(depth: int) -> str:
        query = {k: v for k, v in dict(request.query_params).items() if k != "shown"}
        query["shown"] = depth
        return "/?" + urlencode(query)

    displayed_statement = selected_statement or building
    from collections import defaultdict
    grouped_totals = defaultdict(lambda: {"n": 0, "total": 0})
    for tx in transactions:
        grouped_totals[tx["category"]]["n"] += 1
        grouped_totals[tx["category"]]["total"] += tx["amount_cents"]
    category_totals = [dict(category=name, **values)
                       for name, values in grouped_totals.items()]
    category_totals.sort(key=lambda row: row["total"], reverse=True)
    recurring_other_count = _recurring_other_vendors(building)

    return _render(
        request, "dashboard.html",
        transactions=visible,
        total_count=len(transactions),
        shown_count=len(visible),
        remaining_count=len(transactions) - len(visible),
        next_batch=min(PAGE_SIZE, len(transactions) - len(visible)),
        more_url=_at_depth(shown + PAGE_SIZE),
        all_url=_at_depth(len(transactions)),
        totals=category_totals,
        statements=sorted(set(statement.available_statements())
                          | {calendar_month, building}
                          | {statement.current_statement(today, bank=card)
                             for card in card_banks},
                          reverse=True),
        # The filter only offers categories that actually appear in the list,
        # while the add and edit pickers keep the full set.
        filter_categories=db.known_categories(),
        all_categories=_all_categories(),
        selected_statement=selected_statement,
        selected_category=category,
        search=search or "",
        selected_bank=bank,
        hidden_inter_count=hidden_inter_count,
        recurring_other_count=(recurring_other_count
                               if selected_statement == building else 0),
        card_banks=card_banks,
        bank_filters=bank_filters,
        active_banks=db.active_banks(),
        spending=spending,
        credits=credits,
        spend_limit=budget.current(today),
        month_end=month_end,
        today=today.isoformat(),
        export_query=export_query,
        sort=sort,
        direction=direction,
        sort_links=_sort_links(filters, sort, direction),
        return_to=str(request.url.path) + (f"?{urlencode(dict(request.query_params))}"
                                           if request.query_params else ""),
        building_statement=building,
        selected_period=(statement.period_label(selected_statement, bank=bank)
                         if bank else
                         f"Inter {statement.period_label(selected_statement, bank='Inter')} · "
                         f"Itaú {statement.period_label(selected_statement, bank='Itaú')}"),
        displayed_statement=displayed_statement,
        previous_statement=db.shift_month(displayed_statement, -1),
        following_statement=db.shift_month(displayed_statement, 1),
        is_building_statement=displayed_statement == building,
        current_calendar_month=calendar_month,
    )


def _group_recurring_other(month: str) -> list[dict]:
    from collections import defaultdict

    by_name = defaultdict(list)
    for tx in db.list_transactions(statement=month):
        if tx["category"] == categorize_mod.OTHER:
            key = categorize_mod.normalize(merchants.canonical(tx["merchant"]))
            if key:
                by_name[key].append(tx)

    clusters: list[dict] = []
    for name in sorted(by_name, key=lambda value: (len(value), value)):
        match = next((group for group in clusters
                      if any(name == member or name.startswith(member + " ")
                             or member.startswith(name + " ")
                             for member in group["names"])), None)
        if match is None:
            clusters.append({"names": [name], "rows": list(by_name[name])})
        else:
            match["names"].append(name)
            match["rows"].extend(by_name[name])
    candidates = []
    for group in clusters:
        if len(group["rows"]) < 2:
            continue
        pattern = min(group["names"], key=lambda value: (len(value), value))
        candidates.append({"pattern": pattern,
                           "merchant": group["rows"][0]["merchant"],
                           "rows": group["rows"],
                           "count": len(group["rows"]),
                           "total": sum(r["amount_cents"] for r in group["rows"])})
    return sorted(candidates, key=lambda item: (-item["count"], item["merchant"].casefold()))


def _recurring_other_vendors(month: str) -> int:
    return len(_group_recurring_other(month))


@app.get("/recurring-categories", response_class=HTMLResponse)
def recurring_categories_page(request: Request):
    month = (request.query_params.get("month") or "").strip()
    if len(month) != 7 or month[4] != "-":
        month = statement.current_statement(date.today(), bank="Itaú")
    candidates = _group_recurring_other(month)
    return _render(request, "recurring_categories.html", candidates=candidates,
                   month=month, month_label=month_title(month),
                   all_categories=[c for c in _all_categories()
                                   if c != categorize_mod.OTHER])


@app.post("/recurring-categories/apply")
async def apply_recurring_category(request: Request):
    form = await request.form()
    month = (form.get("month") or "").strip()
    try:
        date.fromisoformat(month + "-01")
    except ValueError:
        return JSONResponse({"error": "Choose a valid bill month."}, status_code=400)

    candidates = {item["pattern"]: item for item in _group_recurring_other(month)}
    allowed = set(_all_categories())
    submitted = []
    for key in form:
        if not key.startswith("pattern_"):
            continue
        suffix = key.removeprefix("pattern_")
        pattern = categorize_mod.normalize(form.get(key) or "")
        if pattern not in candidates:
            continue
        category = (form.get(f"new_category_{suffix}") or "").strip()
        if not category:
            category = (form.get(f"category_{suffix}") or "").strip()
        if not category:
            continue
        if category.casefold() == categorize_mod.OTHER.casefold():
            return JSONResponse({"error": "Choose a category other than Other."}, status_code=400)
        if category not in allowed and len(category) < 2:
            return JSONResponse({"error": "New category names must have at least two characters."}, status_code=400)
        matched = [tx for tx in db.list_transactions(statement=month)
                   if tx["category"] == categorize_mod.OTHER
                   and (name := categorize_mod.normalize(merchants.canonical(tx["merchant"])))
                   and (name == pattern or name.startswith(pattern + " "))]
        if len(matched) < 2:
            continue
        submitted.append((pattern, category, matched))

    if not submitted:
        return JSONResponse({"error": "Choose a category for at least one vendor."}, status_code=400)

    applied = []
    for pattern, category, matched in submitted:
        categorize_mod.learn(pattern, category)
        db.bulk_update([tx["id"] for tx in matched], category=category)
        applied.append({"pattern": pattern, "category": category,
                        "count": len(matched), "merchant": matched[0]["merchant"]})
    return JSONResponse({"applied": applied})


@app.get("/settings", response_class=HTMLResponse)
def settings_page(request: Request):
    banks = db.all_banks()
    card_banks = db.card_banks()
    income_setting = db.get_setting_record(OVERVIEW_INCOME_KEY)
    savings_setting = db.get_setting_record(OVERVIEW_SAVINGS_KEY)
    return _render(request, "settings.html", banks=banks, card_banks=card_banks,
                   active_banks=db.active_banks(),
                   cutoffs={bank: statement.cutoff_day(bank) for bank in card_banks},
                   bank_dependencies={bank: db.bank_dependencies(bank)
                                      for bank in banks},
                   rules=db.list_merchant_rules(),
                   upload_templates=enabled_upload_templates(),
                   available_upload_templates=UPLOAD_TEMPLATES,
                   overview_income_cents=(int(income_setting["value"])
                                          if income_setting else None),
                   overview_savings_cents=(int(savings_setting["value"])
                                           if savings_setting else None),
                   overview_savings_updated=(savings_setting["updated_at"]
                                             if savings_setting else None),
                   all_categories=_all_categories(),
                   currency=config.CURRENCY, date_order=config.DATE_ORDER)


@app.post("/settings/overview")
async def save_overview_settings(request: Request):
    form = await request.form()
    income, income_error = parse_optional_positive_cents(
        form.get("monthly_income") or "")
    savings, savings_error = parse_optional_positive_cents(
        form.get("savings_amount") or "")
    errors = [error for error in (income_error, savings_error) if error]
    if errors:
        return _redirect("/settings", error=" ".join(errors))

    for key, amount in ((OVERVIEW_INCOME_KEY, income),
                        (OVERVIEW_SAVINGS_KEY, savings)):
        if amount is None:
            db.delete_settings(key)
        else:
            db.set_setting(key, str(amount))
    return _redirect("/settings", notice="Overview income and savings settings saved.")


@app.post("/settings/upload-templates")
async def save_upload_templates(request: Request):
    form = await request.form()
    selected = sorted(key.removeprefix("template_") for key in form
                      if key.startswith("template_")
                      and key.removeprefix("template_") in UPLOAD_TEMPLATES)
    if not selected:
        return _redirect("/settings", error="Enable at least one screenshot template.")
    db.set_setting(UPLOAD_TEMPLATES_SETTING,
                   json.dumps(selected, separators=(",", ":")))
    labels = ", ".join(UPLOAD_TEMPLATES[key].split(" (")[0]
                        for key in selected)
    return _redirect("/settings", notice=f"Screenshot templates enabled: {labels}.")


@app.get("/docs/category-rules-guide", response_class=HTMLResponse)
def category_rules_guide():
    guide = BASE_DIR.parent / "docs" / "CATEGORY_RULES_GUIDE.md"
    return FileResponse(guide, media_type="text/markdown; charset=utf-8")


@app.post("/settings/banks")
async def add_bank_setting(request: Request):
    form = await request.form()
    name = (form.get("bank") or "").strip()
    ok, message = db.add_card_bank(name)
    return _redirect("/settings", notice=message if ok else None,
                     error=None if ok else message)


@app.post("/settings/banks/edit")
async def edit_bank_setting(request: Request):
    form = await request.form()
    old = (form.get("old_name") or "").strip()
    new = (form.get("new_name") or "").strip()
    ok, message = db.rename_card_bank(old, new)
    return _redirect("/settings", notice=message if ok else None,
                     error=None if ok else message)


@app.post("/settings/banks/delete")
async def delete_bank_setting(request: Request):
    form = await request.form()
    bank = (form.get("bank") or "").strip()
    transfer_to = (form.get("transfer_to") or "").strip() or None
    ok, message = db.delete_card_bank(bank, transfer_to)
    return _redirect("/settings", notice=message if ok else None,
                     error=None if ok else message)


@app.post("/settings/cutoff")
async def update_bank_cutoff(request: Request):
    form = await request.form()
    bank = (form.get("bank") or "").strip()
    if bank not in db.card_banks():
        return _redirect("/settings", error="Choose a bank from the bank list.")
    try:
        day = int(form.get("cutoff") or "")
    except ValueError:
        return _redirect("/settings", error="Cutoff day must be a number from 1 to 31.")
    if not 1 <= day <= 31:
        return _redirect("/settings", error="Cutoff day must be between 1 and 31.")
    statement.save_cutoff(day, bank)
    return _redirect("/settings", notice=f"{bank} statement cutoff set to day {day}.")


# --------------------------------------------------------------------------
# Spending limit
# --------------------------------------------------------------------------


@app.post("/spending-limit")
async def save_spending_limit(request: Request):
    form = await request.form()
    amount_cents = parsing.parse_money_input(form.get("limit") or "")
    until = parsing.parse_date_input(form.get("until") or "")
    if amount_cents is None or amount_cents <= 0:
        return _redirect("/", error="Give the limit as an amount, like 300,00.")
    if not until:
        return _redirect("/", error="Say which day the limit has to last until.")
    if until < date.today().isoformat():
        return _redirect("/", error="That date has already gone by.")

    budget.save(amount_cents, until)
    return _redirect("/", notice=f"Limit set: {parsing.format_cents(amount_cents)}"
                                f" to last until {until}.")


@app.post("/spending-limit/clear")
def clear_spending_limit():
    budget.clear()
    return _redirect("/", notice="Spending limit removed.")


# --------------------------------------------------------------------------
# Upload -> OCR -> confirm
# --------------------------------------------------------------------------


@app.get("/upload", response_class=HTMLResponse)
def upload_form(request: Request):
    return _render(request, "upload.html",
                   engines=ocr.available_engines(),
                   configured_engine=config.OCR_ENGINE,
                   today=date.today().isoformat())


@app.post("/upload")
async def upload(request: Request):
    """Reads one or many screenshots into a single batch awaiting confirmation."""
    form = await request.form()
    uploads = [f for f in form.getlist("screenshot")
               if isinstance(f, UploadFile) and f.filename]
    if not uploads:
        return _redirect("/upload", error="Choose at least one screenshot.")

    engine = (form.get("engine") or "auto").strip()
    reference = parsing.parse_date_input(form.get("taken_on") or "")

    batch_id = uuid.uuid4().hex
    failures: list[str] = []
    pending_imports: list[dict] = []

    for upload_index, upload_file in enumerate(uploads):
        payload = await upload_file.read()
        if not payload:
            failures.append(f"{upload_file.filename}: file was empty")
            continue
        if len(payload) > config.MAX_UPLOAD_BYTES:
            limit = config.MAX_UPLOAD_BYTES // (1024 * 1024)
            failures.append(f"{upload_file.filename}: larger than {limit} MB")
            continue

        suffix = Path(upload_file.filename).suffix.lower() or ".png"
        if suffix not in {".png", ".jpg", ".jpeg", ".webp", ".heic", ".heif"}:
            failures.append(f"{upload_file.filename}: not a PNG/JPG/WEBP/HEIC image")
            continue

        config.ensure_dirs()
        stored_name = f"{uuid.uuid4().hex}{suffix}"
        stored_path = config.UPLOAD_DIR / stored_name
        stored_path.write_bytes(payload)

        try:
            result = ocr.run_ocr(stored_path, engine=engine or None)
        except Exception as exc:
            stored_path.unlink(missing_ok=True)
            failures.append(f"{upload_file.filename}: {exc}")
            continue

        reference_date = (date.fromisoformat(reference) if reference
                          else parsing.image_taken_on(stored_path) or date.today())
        enabled_templates = enabled_upload_templates()
        parsed = parsing.parse_screenshot(
            result.boxes, reference_date=reference_date,
            enabled_templates=enabled_templates)
        statement_total_cents = None
        statement_month = None
        lines = parsing.group_boxes_into_lines(result.boxes)
        if "itau" in enabled_templates and upload_index == len(uploads) - 1:
            statement_month = statement.current_statement(
                reference_date, bank="Itaú")
            statement_total_cents = itau_parser.extract_statement_total(
                lines, statement_month)
        for tx in parsed:
            tx.source_image = upload_file.filename
        pending_imports.append({
            "filename": stored_name,
            "original_name": upload_file.filename,
            "result": result,
            "parsed": parsed,
            "statement_bank": "Itaú" if statement_total_cents is not None else None,
            "statement_month": statement_month if statement_total_cents is not None else None,
            "statement_total_cents": statement_total_cents,
        })

    if not pending_imports:
        return _redirect("/upload", error="; ".join(failures) or "Nothing could be read.")

    # Resolve uncertain dates using the same purchase when it appears with a
    # visible date in the next screenshot. Do this before duplicate matching.
    parsing.reconcile_screenshot_dates(
        [item["parsed"] for item in pending_imports])
    index = db.duplicate_index()
    total_rows = 0
    for item in pending_imports:
        result = item["result"]
        parsed = item["parsed"]
        dedupe.annotate(parsed, index)
        total_rows += len(parsed)
        db.create_import(
            filename=item["filename"],
            original_name=item["original_name"],
            engine=result.engine,
            raw_text=result.as_text(),
            parsed_json=json.dumps([tx.to_dict() for tx in parsed], ensure_ascii=False),
            batch_id=batch_id,
            boxes_json=result.as_json(),
            statement_bank=item["statement_bank"],
            statement_month=item["statement_month"],
            statement_total_cents=item["statement_total_cents"],
        )

    error = "; ".join(failures) if failures else None
    if total_rows == 0:
        error = ((error + "; ") if error else "") + \
            "No purchases were recognised. The raw OCR text is on the confirm page."
    return _redirect(f"/confirm/{batch_id}", error=error)


@app.get("/confirm/{batch_id}", response_class=HTMLResponse)
def confirm(request: Request, batch_id: str):
    records = db.get_batch(batch_id)
    if not records:
        return _redirect("/", error="That upload no longer exists.")

    rows = []
    for record in records:
        for row in json.loads(record["parsed_json"] or "[]"):
            row["import_id"] = record["id"]
            row["source_image"] = row.get("source_image") or record["original_name"]
            rows.append(row)

    final_record = records[-1]
    statement_total_cents = final_record["statement_total_cents"]
    statement_bank = final_record["statement_bank"]
    statement_month = final_record["statement_month"]
    for row in rows:
        matched_subscription = db.match_subscription(
            row.get("merchant", ""), row.get("bank", "Inter"),
            int(row.get("amount_cents") or 0))
        row["subscription_id"] = int(matched_subscription["id"]) if matched_subscription else None
        row["is_subscription"] = bool(matched_subscription)

    legacy_likely = [r for r in rows
                     if r.get("duplicate_kind") == "likely"
                     and not r.get("duplicate_transaction_id")]
    if legacy_likely:
        index = db.duplicate_index()
        for row in legacy_likely:
            match = index.find(row["occurred_on"], row["merchant"],
                               row["amount_cents"])
            if match and match.kind == "likely" and match.where == "system":
                row["duplicate_transaction_id"] = match.transaction_id

    match_ids = [r.get("duplicate_transaction_id") for r in rows
                 if r.get("duplicate_kind") == "likely"]
    matched_expenses = db.duplicate_expenses(match_ids)
    for row in rows:
        row["duplicate_expense"] = matched_expenses.get(
            row.get("duplicate_transaction_id"))

    blocked = sum(1 for r in rows if r.get("duplicate_kind") == "exact")
    likely = sum(1 for r in rows if r.get("duplicate_kind") == "likely")
    undated = sum(1 for r in rows
                  if r.get("date_source") in ("guess", "fallback", "adjacent"))
    ready = [r for r in rows if r.get("duplicate_kind") != "exact"
             and r.get("date_source") not in ("guess", "fallback", "adjacent")]

    return _render(request, "confirm.html",
                   batch_id=batch_id,
                   records=records,
                   rows=rows,
                   blocked=blocked,
                   likely=likely,
                   undated=undated,
                   ready_count=len(ready),
                   ready_total=sum(r["amount_cents"] for r in ready),
                   statement_bank=statement_bank,
                   statement_month=statement_month,
                   statement_total_cents=statement_total_cents,
                   all_categories=_all_categories(),
                   card_banks=db.card_banks(),
                   today=date.today().isoformat())


@app.post("/confirm/{batch_id}")
async def save_batch(request: Request, batch_id: str):
    records = db.get_batch(batch_id)
    if not records:
        return _redirect("/", error="That upload no longer exists.")

    form = await request.form()
    indexes = sorted({int(key.rsplit("_", 1)[-1]) for key in form
                      if key.startswith("merchant_") and key.rsplit("_", 1)[-1].isdigit()})

    # Re-check against the database at save time, not just at display time, so
    # a stale page cannot slip a same-day duplicate through. Different dates
    # stay distinct, including when the parser had to estimate the date.
    index = db.duplicate_index()

    prepared: list[dict] = []
    skipped_incomplete = 0
    skipped_duplicate = 0

    for position in indexes:
        merchant = (form.get(f"merchant_{position}") or "").strip()
        amount_cents = parsing.parse_money_input(form.get(f"amount_{position}") or "")
        subscription_marked = bool(form.get(f"subscription_{position}"))
        bank = (form.get(f"bank_{position}") or "Inter").strip()
        if bank not in db.card_banks():
            bank = "Inter"
        currency = (form.get(f"currency_{position}") or config.CURRENCY).strip()
        if not form.get(f"include_{position}") and not subscription_marked:
            continue
        occurred_on = parsing.parse_date_input(form.get(f"date_{position}") or "")
        if not merchant or amount_cents is None or not occurred_on:
            skipped_incomplete += 1
            continue

        category = (form.get(f"category_{position}") or "").strip() or categorize_mod.OTHER
        import_id = form.get(f"import_{position}")
        prepared.append({
            "occurred_on": occurred_on,
            "occurred_time": (form.get(f"time_{position}") or "").strip() or None,
            "merchant": merchant,
            "amount_cents": amount_cents,
            "currency": currency,
            "category": category,
            "bank": bank,
            "is_subscription": subscription_marked,
            "subscription_id": (int(match["id"]) if subscription_marked
                                and (match := db.match_subscription(merchant, bank, amount_cents))
                                else None),
            "notes": None,
            "import_id": int(import_id) if import_id and str(import_id).isdigit() else None,
            "raw_line": (form.get(f"raw_{position}") or "").strip() or None,
            "suggested": (form.get(f"suggested_{position}") or "").strip(),
            # A checked row's date was reviewed on this form; compare the
            # submitted date as confirmed even if OCR originally guessed it.
            "date_source": "confirmed",
        })

    groups: dict[object, list[dict]] = defaultdict(list)
    order: list[object] = []
    for row in prepared:
        # Rows typed by hand have no import id, so each gets its own group.
        # `cover()` updates the index as it goes, catching repeated manual rows.
        key = row["import_id"] if row["import_id"] is not None else id(row)
        if key not in groups:
            order.append(key)
        groups[key].append(row)

    rows: list[dict] = []
    for key in order:
        group = groups[key]
        matches = index.cover(
            [(r["occurred_on"], r["merchant"], r["amount_cents"], "confirmed")
             for r in group])
        for row, match in zip(group, matches):
            if match is not None and match.is_blocking:
                skipped_duplicate += 1
                continue
            if row["category"] != row["suggested"]:
                categorize_mod.learn(row["merchant"], row["category"])
            row.pop("suggested", None)
            row.pop("date_source", None)
            rows.append(row)

    saved = db.insert_transactions(rows)
    has_statement_total = any(record["statement_total_cents"] is not None
                              for record in records)
    db.set_batch_status(batch_id, "saved" if saved or has_statement_total else "discarded")

    notice = (f"Saved {saved} transaction(s)." if saved else
              "Saved the statement total; no transactions were added.")
    if skipped_duplicate:
        notice += f" Blocked {skipped_duplicate} duplicate(s)."
    if skipped_incomplete:
        notice += f" Skipped {skipped_incomplete} incomplete row(s)."
    return _redirect("/", notice=notice)


# --------------------------------------------------------------------------
# CSV
# --------------------------------------------------------------------------


@app.post("/statement-cutoff")
async def save_statement_cutoff(request: Request):
    form = await request.form()
    bank = (form.get("bank") or "Inter").strip()
    if bank not in db.card_banks():
        return _redirect("/settings", error="Choose a bank from Settings.")
    try:
        day = int(form.get("cutoff") or "")
    except ValueError:
        return _redirect("/settings", error="Cutoff day must be a number from 1 to 31.")
    if day < 1 or day > 31:
        return _redirect("/settings", error="Cutoff day must be between 1 and 31.")
    statement.save_cutoff(day, bank)
    return _redirect("/settings", notice=f"{bank} statement cutoff set to day {day} of each month.")


@app.get("/export.csv")
def export_csv(request: Request):
    selected_statement = _statement_filter(request)
    category = request.query_params.get("category") or None
    search = request.query_params.get("q") or None

    transactions = db.list_transactions(statement=selected_statement,
                                        category=category, search=search)
    body = csv_io.export_rows(transactions)

    stamp = selected_statement or date.today().isoformat()
    filename = f"spending-{stamp}.csv"
    return Response(
        content=body,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.get("/import-csv", response_class=HTMLResponse)
def import_csv_form(request: Request):
    return _render(request, "import_csv.html", columns=csv_io.COLUMNS)


@app.post("/import-csv")
async def import_csv(request: Request):
    form = await request.form()
    upload_file = form.get("file")
    if not isinstance(upload_file, UploadFile) or not upload_file.filename:
        return _redirect("/import-csv", error="Choose a CSV file first.")

    payload = await upload_file.read()
    if not payload:
        return _redirect("/import-csv", error="That file was empty.")
    if len(payload) > config.MAX_UPLOAD_BYTES:
        return _redirect("/import-csv", error="That file is too large.")

    for encoding in ("utf-8-sig", "utf-8", "latin-1"):
        try:
            text = payload.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    else:
        return _redirect("/import-csv", error="Could not decode that file as text.")

    try:
        parsed, problems = csv_io.parse_csv(text)
    except csv_io.CsvFormatError as exc:
        return _redirect("/import-csv", error=str(exc))

    if not parsed:
        detail = problems[0] if problems else "no usable rows found"
        return _redirect("/import-csv", error=f"Nothing to import: {detail}")

    for tx in parsed:
        tx.source_image = upload_file.filename
        tx.merchant = merchants.canonical(tx.merchant)
        if not tx.category:
            tx.category = categorize_mod.categorize(tx.merchant, tx.amount_cents)

    dedupe.annotate(parsed, db.duplicate_index())

    batch_id = uuid.uuid4().hex
    db.create_import(
        filename="",
        original_name=upload_file.filename,
        engine="csv",
        raw_text="\n".join(problems) if problems else text[:20000],
        parsed_json=json.dumps([tx.to_dict() for tx in parsed], ensure_ascii=False),
        batch_id=batch_id,
    )
    error = f"{len(problems)} row(s) had problems, listed on this page." if problems else None
    return _redirect(f"/confirm/{batch_id}", error=error)


# --------------------------------------------------------------------------
# Import history
# --------------------------------------------------------------------------


@app.get("/imports", response_class=HTMLResponse)
def imports_page(request: Request):
    return _render(request, "imports.html", imports=db.list_imports())


@app.get("/review/{import_id}")
def review_redirect(import_id: int):
    """Re-reviewing a single import means opening the batch it belongs to."""
    record = db.get_import(import_id)
    if record is None:
        return _redirect("/imports", error="That import no longer exists.")
    return _redirect(f"/confirm/{record['batch_id'] or ('single-' + str(import_id))}")


@app.post("/imports/{import_id}/delete")
def delete_import(import_id: int):
    filename = db.delete_import(import_id)
    if filename:
        (config.UPLOAD_DIR / filename).unlink(missing_ok=True)
    return _redirect("/imports", notice="Import deleted.")


@app.get("/imports/{import_id}/image")
def import_image(import_id: int):
    record = db.get_import(import_id)
    if record is None or not record["filename"]:
        return _redirect("/imports", error="That import has no image.")
    # Resolved through the DB record, so no user-supplied path reaches disk.
    path = config.UPLOAD_DIR / record["filename"]
    if not path.exists():
        return _redirect("/imports", error="The image file is missing.")
    return FileResponse(path)


# --------------------------------------------------------------------------
# Manual transaction editing
# --------------------------------------------------------------------------


@app.post("/transactions/new")
async def create_transaction(request: Request):
    form = await request.form()
    merchant = merchants.canonical((form.get("merchant") or "").strip())
    amount_cents = parsing.parse_money_input(form.get("amount") or "")
    occurred_on = parsing.parse_date_input(form.get("date") or "")
    if not merchant or amount_cents is None or not occurred_on:
        return _redirect("/", error="Merchant, amount and date are all required.")

    category = (form.get("category") or "").strip() or categorize_mod.categorize(
        merchant, amount_cents)
    bank = (form.get("bank") or "Inter").strip()
    if bank not in db.card_banks():
        bank = "Inter"
    db.insert_transactions([{
        "occurred_on": occurred_on,
        "occurred_time": (form.get("time") or "").strip() or None,
        "merchant": merchant,
        "amount_cents": amount_cents,
        "currency": config.CURRENCY,
        "category": category,
        "bank": bank,
        "notes": None,
        "import_id": None,
        "raw_line": None,
    }])
    return _redirect("/", notice="Transaction added.")


@app.get("/transactions/{tx_id}/edit", response_class=HTMLResponse)
def edit_transaction_form(request: Request, tx_id: int):
    tx = db.get_transaction(tx_id)
    if tx is None:
        return _redirect("/", error="That transaction no longer exists.")
    transaction_banks = db.card_banks()
    if tx["bank"] not in transaction_banks:
        transaction_banks.append(tx["bank"])
    return _render(request, "edit.html", tx=tx, all_categories=_all_categories(),
                   card_banks=transaction_banks)


@app.post("/transactions/{tx_id}/edit")
async def edit_transaction(request: Request, tx_id: int):
    tx = db.get_transaction(tx_id)
    if tx is None:
        return _redirect("/", error="That transaction no longer exists.")

    form = await request.form()
    merchant = merchants.canonical((form.get("merchant") or "").strip())
    amount_cents = parsing.parse_money_input(form.get("amount") or "")
    occurred_on = parsing.parse_date_input(form.get("date") or "")
    if not merchant or amount_cents is None or not occurred_on:
        return _redirect(f"/transactions/{tx_id}/edit",
                         error="Merchant, amount and date are all required.")

    category = (form.get("category") or "").strip() or categorize_mod.OTHER
    bank = (form.get("bank") or "Inter").strip()
    if bank not in db.card_banks() and bank != tx["bank"]:
        bank = "Inter"
    db.update_transaction(
        tx_id,
        merchant=merchant,
        amount_cents=amount_cents,
        occurred_on=occurred_on,
        occurred_time=(form.get("time") or "").strip() or None,
        category=category,
        bank=bank,
        is_subscription=bool(form.get("is_subscription")),
        subscription_id=(int(match["id"]) if form.get("is_subscription")
                         and (match := db.match_subscription(merchant, bank, amount_cents))
                         else None),
    )
    if category != tx["category"]:
        categorize_mod.learn(merchant, category)
    return _redirect("/", notice="Transaction updated.")


@app.post("/transactions/{tx_id}/delete")
def remove_transaction(tx_id: int):
    db.delete_transaction(tx_id)
    return _redirect("/", notice="Transaction deleted.")


@app.post("/transactions/bulk-edit")
async def bulk_edit(request: Request):
    """Recategorises and/or re-dates every ticked row in one go."""
    form = await request.form()
    back = (form.get("return_to") or "/").strip() or "/"
    if not back.startswith("/"):
        back = "/"

    tx_ids = [int(v) for v in form.getlist("tx_ids") if str(v).isdigit()]
    category = (form.get("bulk_category") or "").strip()
    occurred_on = parsing.parse_date_input(form.get("bulk_date") or "")
    bank = (form.get("bulk_bank") or "").strip()
    if bank not in db.card_banks():
        bank = ""
    if not tx_ids:
        return _redirect(back, error="Tick at least one transaction first.")
    if not category and not occurred_on and not bank:
        return _redirect(back, error="Pick a category, a date, a bank, or a combination.")

    changed = db.bulk_update(tx_ids, category=category or None,
                            occurred_on=occurred_on or None,
                            bank=bank or None)
    # Teach the categoriser from the correction, so the next import of the same
    # merchant lands in the right place on its own.
    if category:
        for tx_id in tx_ids:
            tx = db.get_transaction(tx_id)
            if tx is not None:
                categorize_mod.learn(tx["merchant"], category)

    applied = " and ".join(filter(None, [
        f"category {category}" if category else "",
        f"date {occurred_on}" if occurred_on else "",
        f"bank {bank}" if bank else "",
    ]))
    return _redirect(back, notice=f"Changed {changed} transaction(s): {applied}.")


# --------------------------------------------------------------------------
# Learned rules
# --------------------------------------------------------------------------


@app.get("/rules", response_class=HTMLResponse)
def rules_page(request: Request):
    return _redirect("/settings#category-rules")


@app.post("/settings/category-rules/save")
async def save_category_rule(request: Request):
    form = await request.form()
    pattern = (form.get("pattern") or "").strip()
    category = (form.get("category") or "").strip()
    previous = (form.get("previous_pattern") or "").strip() or None
    if category not in _all_categories():
        return _redirect("/settings", error="Choose a category from the list.")
    ok, message = db.save_merchant_rule(pattern, category, previous)
    return _redirect("/settings", notice=message if ok else None,
                     error=None if ok else message)


@app.post("/rules/delete")
async def delete_rule(request: Request):
    form = await request.form()
    pattern = (form.get("pattern") or "").strip()
    if pattern:
        db.delete_merchant_rule(pattern)
    return _redirect("/settings", notice="Category rule removed.")


# --------------------------------------------------------------------------
# Installment plans
# --------------------------------------------------------------------------


def _installment_form(form, month: str,
                      allowed_banks: list[str] | None = None
                      ) -> tuple[dict | None, str | None]:
    """Read a plan using either its explicit start month or bill-month counter."""
    description = (form.get("description") or "").strip()
    bank = (form.get("bank") or "").strip()
    monthly_cents = parsing.parse_money_input(form.get("monthly") or "")
    current_raw = (form.get("current") or "").strip()
    first_month_raw = (form.get("first_month") or "").strip()
    total_raw = (form.get("total") or "").strip()

    if not description or not bank:
        return None, "Give the expense a name and a bank."
    if bank not in (allowed_banks if allowed_banks is not None else db.active_banks()):
        return None, "Choose an active bank from Settings."
    if monthly_cents is None or monthly_cents <= 0:
        return None, "The installment amount must be a positive number."
    if not total_raw.isdigit():
        return None, "The total number of installments must be a whole number."
    if not first_month_raw and not current_raw.lstrip("-").isdigit():
        return None, "Enter which installment is billed this month."

    total = int(total_raw)
    if total < 1:
        return None, "A plan needs at least one installment."
    if first_month_raw:
        try:
            date.fromisoformat(first_month_raw + "-01")
        except ValueError:
            return None, "Choose a valid start month."
        first_month = first_month_raw
    else:
        current = int(current_raw)
        first_month = db.shift_month(month, -(current - 1))
    if not first_month_raw and current > total:
        return None, (f"This month cannot be installment {current} of a "
                      f"{total}-installment plan.")

    return {
        "description": description,
        "monthly_cents": monthly_cents,
        "total": total,
        "first_month": first_month,
        "bank": bank,
    }, None


def _view_month(request: Request) -> str:
    """The bill month the commitment screens are showing."""
    asked = (request.query_params.get("month") or "").strip()
    if len(asked) == 7 and asked[4] == "-":
        try:
            date.fromisoformat(asked + "-01")
            return asked
        except ValueError:
            pass
    return commitments.this_month()


def _installment_sort_links(month: str, bank: str | None, finished: bool,
                            sort: str, direction: str) -> dict[str, dict]:
    from urllib.parse import urlencode

    columns = ("description", "bank", "amount", "due", "progress", "owed", "ends")
    links = {}
    for column in columns:
        active = column == sort
        next_direction = "desc" if active and direction == "asc" else "asc"
        query = {"month": month}
        if bank:
            query["bank"] = bank
        if finished:
            query["finished"] = "1"
        query.update(sort=column, dir=next_direction)
        links[column] = {
            "url": "/installments?" + urlencode(query),
            "active": active,
            "arrow": ("\u25b2" if direction == "asc" else "\u25bc") if active else "",
        }
    return links


@app.get("/installments", response_class=HTMLResponse)
def installments_page(request: Request):
    bank = request.query_params.get("bank") or None
    month = _view_month(request)
    show_finished = request.query_params.get("finished") == "1"
    sort = request.query_params.get("sort", "amount")
    sort_keys = {
        "description": lambda p: p.description.casefold(),
        "bank": lambda p: p.bank.casefold(),
        "amount": lambda p: p.monthly_cents,
        "due": lambda p: p.number,
        "progress": lambda p: p.percent_paid,
        "owed": lambda p: p.remaining_cents,
        "ends": lambda p: p.last_month,
    }
    if sort not in sort_keys:
        sort = "amount"
    direction = request.query_params.get("dir", "desc")
    if direction not in {"asc", "desc"}:
        direction = "desc"

    rows = db.list_installments()
    shown = [r for r in rows if not bank or r["bank"] == bank]
    visible = commitments.plans(shown, month)
    if not show_finished:
        visible = [p for p in visible if not p.finished]
    visible.sort(key=sort_keys[sort], reverse=direction == "desc")

    return _render(
        request, "installments.html",
        plans=visible,
        totals=commitments.installment_totals(shown, month),
        by_bank=commitments.by_bank(rows, month=month),
        banks=db.all_banks(),
        active_banks=db.active_banks(),
        selected_bank=bank,
        overall=commitments.installment_totals(rows, month),
        month=month,
        month_label=month_title(month),
        sort=sort,
        direction=direction,
        sort_links=_installment_sort_links(month, bank, show_finished, sort, direction),
        is_current_month=month == commitments.this_month(),
        current_month=commitments.this_month(),
        prev_month=db.shift_month(month, -1),
        next_month=db.shift_month(month, 1),
        show_finished=show_finished,
    )


@app.post("/installments/new")
async def create_installment(request: Request):
    form = await request.form()
    month = (form.get("month") or "").strip() or statement.current_statement()
    values, error = _installment_form(form, month)
    if error:
        return _redirect(f"/installments?month={month}", error=error)
    db.create_installment(**values)
    return _redirect(f"/installments?month={month}",
                     notice=f"Added {values['description']}.")


@app.get("/installments/{item_id}/edit", response_class=HTMLResponse)
def edit_installment_form(request: Request, item_id: int):
    row = db.get_installment(item_id)
    if row is None:
        return _redirect("/installments", error="That plan no longer exists.")
    month = _view_month(request)
    banks = db.active_banks()
    if row["bank"] not in banks:
        banks.append(row["bank"])
    return _render(request, "installment_edit.html", item=row,
                   plan=commitments.Plan.from_row(row, month), month=month,
                   banks=banks)


@app.post("/installments/{item_id}/edit")
async def edit_installment(request: Request, item_id: int):
    existing = db.get_installment(item_id)
    if existing is None:
        return _redirect("/installments", error="That plan no longer exists.")
    form = await request.form()
    month = (form.get("month") or "").strip() or statement.current_statement()
    allowed_banks = db.active_banks()
    if existing["bank"] not in allowed_banks:
        allowed_banks.append(existing["bank"])
    values, error = _installment_form(form, month, allowed_banks)
    if error:
        return _redirect(f"/installments/{item_id}/edit?month={month}", error=error)
    db.update_installment(
        item_id, description=values["description"],
        monthly_cents=values["monthly_cents"],
        total_installments=values["total"],
        first_month=values["first_month"], bank=values["bank"])
    return _redirect(f"/installments?month={month}", notice="Plan updated.")


@app.post("/installments/{item_id}/delete")
def remove_installment(item_id: int):
    db.delete_installment(item_id)
    return _redirect("/installments", notice="Plan removed.")


# --------------------------------------------------------------------------
# Subscriptions
# --------------------------------------------------------------------------


def _subscription_form(form, allowed_banks: list[str] | None = None
                      ) -> tuple[dict | None, str | None]:
    description = (form.get("description") or "").strip()
    bank = (form.get("bank") or "").strip()
    monthly_cents = parsing.parse_money_input(form.get("monthly") or "")

    if not description or not bank:
        return None, "Give the subscription a name and a bank."
    if bank not in (allowed_banks if allowed_banks is not None else db.active_banks()):
        return None, "Choose an active bank from Settings."
    if monthly_cents is None or monthly_cents <= 0:
        return None, "The monthly amount must be a positive number."
    return {"description": description, "monthly_cents": monthly_cents,
            "bank": bank}, None


@app.get("/subscriptions", response_class=HTMLResponse)
def subscriptions_page(request: Request):
    bank = request.query_params.get("bank") or None
    rows = db.list_subscriptions()
    shown = [r for r in rows if not bank or r["bank"] == bank]

    per_bank = {}
    for row in rows:
        entry = per_bank.setdefault(row["bank"], {"bank": row["bank"], "count": 0,
                                                  "monthly_cents": 0})
        entry["count"] += 1
        entry["monthly_cents"] += row["monthly_cents"]

    return _render(
        request, "subscriptions.html",
        subscriptions=shown,
        subscription_choices=rows,
        linked_charges={int(r["id"]): db.linked_subscription_charges(int(r["id"]))
                        for r in shown},
        unlinked_charges=db.unlinked_subscription_charges(),
        totals=commitments.subscription_totals(shown),
        overall=commitments.subscription_totals(rows),
        by_bank=sorted(per_bank.values(), key=lambda e: -e["monthly_cents"]),
        banks=db.all_banks(),
        all_banks=db.all_banks(),
        active_banks=db.active_banks(),
        selected_bank=bank,
    )


@app.post("/subscriptions/link-charge")
async def link_subscription_charge(request: Request):
    form = await request.form()
    try:
        charge_id = int(form.get("charge_id", ""))
        subscription_id = int(form.get("subscription_id", ""))
    except (TypeError, ValueError):
        return _redirect("/subscriptions", error="Choose a charge and subscription.")
    charge = db.get_transaction(charge_id)
    subscription = db.get_subscription(subscription_id)
    if (not charge or not charge["is_subscription"] or not subscription
            or charge["bank"] != subscription["bank"]):
        return _redirect("/subscriptions", error="That subscription charge could not be linked.")
    db.link_subscription_charge(charge_id, subscription_id)
    return _redirect("/subscriptions", notice=f"Linked {charge['merchant']} to {subscription['description']}.")


@app.post("/subscriptions/new")
async def create_subscription(request: Request):
    form = await request.form()
    values, error = _subscription_form(form)
    if error:
        return _redirect("/subscriptions", error=error)
    db.create_subscription(**values)
    return _redirect("/subscriptions", notice=f"Added {values['description']}.")


@app.get("/subscriptions/{item_id}/edit", response_class=HTMLResponse)
def edit_subscription_form(request: Request, item_id: int):
    row = db.get_subscription(item_id)
    if row is None:
        return _redirect("/subscriptions", error="That subscription no longer exists.")
    banks = db.active_banks()
    if row["bank"] not in banks:
        banks.append(row["bank"])
    return _render(request, "subscription_edit.html", item=row, banks=banks)


@app.post("/subscriptions/{item_id}/edit")
async def edit_subscription(request: Request, item_id: int):
    existing = db.get_subscription(item_id)
    if existing is None:
        return _redirect("/subscriptions", error="That subscription no longer exists.")
    form = await request.form()
    allowed_banks = db.active_banks()
    if existing["bank"] not in allowed_banks:
        allowed_banks.append(existing["bank"])
    values, error = _subscription_form(form, allowed_banks)
    if error:
        return _redirect(f"/subscriptions/{item_id}/edit", error=error)
    db.update_subscription(item_id, description=values["description"],
                           monthly_cents=values["monthly_cents"], bank=values["bank"])
    return _redirect("/subscriptions", notice="Subscription updated.")


@app.post("/subscriptions/{item_id}/delete")
def remove_subscription(item_id: int):
    db.delete_subscription(item_id)
    return _redirect("/subscriptions", notice="Subscription removed.")


# --------------------------------------------------------------------------
# Fixed monthly expenses
# --------------------------------------------------------------------------


def _fixed_form(form) -> tuple[dict | None, str | None]:
    description = (form.get("description") or "").strip()
    monthly_cents = parsing.parse_money_input(form.get("monthly") or "")
    due_raw = (form.get("due_day") or "").strip()

    if not description:
        return None, "Give the expense a name."
    if monthly_cents is None or monthly_cents <= 0:
        return None, "The amount must be a positive number."
    due_day = None
    if due_raw:
        if not due_raw.isdigit() or not 1 <= int(due_raw) <= 31:
            return None, "The due day must be a number between 1 and 31."
        due_day = int(due_raw)

    return {"description": description, "monthly_cents": monthly_cents,
            "due_day": due_day}, None


@app.get("/fixed", response_class=HTMLResponse)
def fixed_page(request: Request):
    month = _view_month(request)
    rows = db.list_fixed_expenses(month)

    return _render(
        request, "fixed.html",
        expenses=rows,
        totals=commitments.fixed_totals(rows),
        month=month,
        is_current_month=month == commitments.this_month(),
        current_month=commitments.this_month(),
        prev_month=db.shift_month(month, -1),
        next_month=db.shift_month(month, 1),
        today=date.today().isoformat(),
    )


@app.post("/fixed/new")
async def create_fixed(request: Request):
    form = await request.form()
    month = (form.get("month") or "").strip() or commitments.this_month()
    values, error = _fixed_form(form)
    if error:
        return _redirect(f"/fixed?month={month}", error=error)
    db.create_fixed_expense(**values)
    return _redirect(f"/fixed?month={month}",
                     notice=f"Added {values['description']}.")


@app.post("/fixed/{item_id}/toggle")
async def toggle_fixed(request: Request, item_id: int):
    """Ticks a bill off for one month, or un-ticks it."""
    row = db.get_fixed_expense(item_id)
    if row is None:
        return _redirect("/fixed", error="That expense no longer exists.")

    form = await request.form()
    month = (form.get("month") or "").strip() or commitments.this_month()
    paid = bool(form.get("paid"))
    db.set_fixed_expense_paid(item_id, month, paid)

    state = "paid" if paid else "pending"
    return _redirect(f"/fixed?month={month}",
                     notice=f"{row['description']} marked {state} for {month}.")


@app.get("/fixed/{item_id}/edit", response_class=HTMLResponse)
def edit_fixed_form(request: Request, item_id: int):
    row = db.get_fixed_expense(item_id)
    if row is None:
        return _redirect("/fixed", error="That expense no longer exists.")
    return _render(request, "fixed_edit.html", item=row,
                   month=_view_month(request),
                   months_paid=db.fixed_expense_months())


@app.post("/fixed/{item_id}/edit")
async def edit_fixed(request: Request, item_id: int):
    if db.get_fixed_expense(item_id) is None:
        return _redirect("/fixed", error="That expense no longer exists.")
    form = await request.form()
    values, error = _fixed_form(form)
    if error:
        return _redirect(f"/fixed/{item_id}/edit", error=error)
    db.update_fixed_expense(item_id, **values)
    return _redirect("/fixed", notice="Expense updated.")


@app.post("/fixed/{item_id}/delete")
def remove_fixed(item_id: int):
    db.delete_fixed_expense(item_id)
    return _redirect("/fixed", notice="Expense removed.")


# --------------------------------------------------------------------------
# Summary
# --------------------------------------------------------------------------


def _summary_statement_month(month: str, today: date | None = None) -> str:
    """Preserves Summary's selected-calendar-month to card-statement mapping."""
    today = today or date.today()
    current_month = commitments.this_month(today)
    anchor = statement.current_statement(today, bank="Itaú")
    return db.shift_month(anchor, db.months_between(current_month, month))


def _summary_components(month: str, transactions, installment_rows,
                        subscription_rows, fixed_rows) -> dict:
    """The four totals shared by Summary and Overview."""
    # Negative rows are refunds/estornos; net them off the card total.
    card_cents = sum(tx["amount_cents"] for tx in transactions
                     if not tx["is_subscription"])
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


@app.get("/summary", response_class=HTMLResponse)
def summary_page(request: Request):
    asked = (request.query_params.get("month") or "").strip()
    if len(asked) == 7 and asked[4] == "-" and asked[:4].isdigit():
        month = asked
    else:
        month = commitments.this_month()
    current_month = commitments.this_month()
    months = sorted(
        set(statement.available_statements()) | set(db.available_months())
        | {month, current_month, db.shift_month(current_month, 1)},
        reverse=True,
    )

    today = date.today()
    statement_month = _summary_statement_month(month, today)
    itau_statement_month = statement_month
    card_banks = db.card_banks()
    transactions = []
    for bank_name in card_banks:
        transactions.extend(db.list_transactions(statement=statement_month,
                                                  bank=bank_name))
    # Net card spending per bank: refunds/estornos (negative rows) reduce it.
    card_spending_by_bank = {
        bank_name: sum(t["amount_cents"] for t in transactions
                       if t["bank"] == bank_name)
        for bank_name in card_banks
    }
    subscription_spending_by_bank = {
        bank_name: sum(t["amount_cents"] for t in transactions
                       if t["amount_cents"] > 0 and t["bank"] == bank_name
                       and t["is_subscription"])
        for bank_name in card_banks
    }
    card_counts = {
        bank_name: sum(1 for t in transactions
                       if t["amount_cents"] > 0 and t["bank"] == bank_name)
        for bank_name in card_banks
    }
    statement_periods = {
        bank_name: statement.period_label(statement_month, bank=bank_name)
        for bank_name in card_banks
    }
    bank_bill_totals = {
        bank_name: db.latest_statement_total(bank_name, statement_month)
        for bank_name in card_banks
    }

    installment_rows = db.list_installments()
    subscription_rows = db.list_subscriptions()
    fixed_rows = db.list_fixed_expenses(month)

    components = _summary_components(month, transactions, installment_rows,
                                     subscription_rows, fixed_rows)
    installments = components["installments"]
    subscriptions = components["subscriptions"]
    fixed = components["fixed"]
    card_expenses_for_total = components["card_expenses_for_total"]
    itau_bill_rollups = commitments.by_bank(installment_rows, subscription_rows,
                                            month=itau_statement_month)
    itau_card_spending = card_spending_by_bank.get("Itaú", 0)
    itau_installments = sum(
        bank.monthly_cents for bank in itau_bill_rollups
        if bank.bank.casefold() == "itaú"
    )
    itau_total = itau_card_spending + itau_installments
    summary_banks = [bank for bank in card_banks if bank == "Itaú"]

    committed = components["committed_total"]

    category_totals = {}
    merchant_totals = {}
    for tx in transactions:
        if tx["is_subscription"]:
            continue
        category_totals[tx["category"]] = (
            category_totals.get(tx["category"], 0) + tx["amount_cents"])
        if tx["amount_cents"] > 0:
            entry = merchant_totals.setdefault(
                tx["merchant"], {"merchant": tx["merchant"], "n": 0, "total": 0})
            entry["n"] += 1
            entry["total"] += tx["amount_cents"]
    top_categories = sorted(
        ({"category": name, "total": amount}
         for name, amount in category_totals.items()),
        key=lambda row: row["total"], reverse=True)[:5]
    top_merchants = sorted(merchant_totals.values(),
                           key=lambda row: row["total"], reverse=True)[:5]

    return _render(
        request, "summary.html",
        month=month,
        months=months,
        is_current_month=month == current_month,
        current_month=current_month,
        prev_month=db.shift_month(month, -1),
        next_month=db.shift_month(month, 1),
        card_spending_by_bank=card_spending_by_bank,
        itau_card_spending=itau_card_spending,
        itau_installments=itau_installments,
        itau_total=itau_total,
        card_counts=card_counts,
        summary_banks=summary_banks,
        itau_statement_month=itau_statement_month,
        card_count=len(transactions),
        installments=installments,
        subscriptions=subscriptions,
        fixed=fixed,
        monthly_total=components["monthly_total"],
        card_expenses_for_total=card_expenses_for_total,
        subscription_spending_by_bank=subscription_spending_by_bank,
        bank_bill_totals=bank_bill_totals,
        committed_total=committed,
        top_categories=top_categories,
        top_merchants=top_merchants,
        statement_month=statement_month,
        statement_periods=statement_periods,
    )


@app.get("/overview", response_class=HTMLResponse)
def overview_page(request: Request):
    month = _view_month(request)
    current_month = commitments.this_month()
    statement_month = _summary_statement_month(month)
    card_banks = db.card_banks()
    transactions = []
    for bank_name in card_banks:
        transactions.extend(db.list_transactions(statement=statement_month,
                                                  bank=bank_name))

    installment_rows = db.list_installments()
    subscription_rows = db.list_subscriptions()
    fixed_rows = db.list_fixed_expenses(month)
    parts = _summary_components(month, transactions, installment_rows,
                                subscription_rows, fixed_rows)
    installment_plans = commitments.plans(installment_rows, month)

    # These are the same transaction list and aggregates used by Spending.
    category_rows = db.totals_by_category(statement=statement_month)
    category_max = max((int(row["total"] or 0) for row in category_rows), default=0)
    categories = [{
        "category": row["category"],
        "count": row["n"],
        "total": int(row["total"] or 0),
        "width": (max(0, int(row["total"] or 0)) * 100 / category_max
                  if category_max > 0 else 0),
    } for row in category_rows]

    recent_months = [db.shift_month(statement_month, offset)
                     for offset in range(-5, 1)]
    spending_history = []
    for bill_month in recent_months:
        period_rows = db.list_transactions(statement=bill_month)
        positive = sum(row["amount_cents"] for row in period_rows
                       if row["amount_cents"] > 0)
        spending_history.append({
            "month": bill_month,
            "total": positive,
            "count": len(period_rows),
        })
    history_max = max((row["total"] for row in spending_history), default=0)
    for row in spending_history:
        row["width"] = row["total"] * 100 / history_max if history_max else 0

    installment_totals = parts["installments"]
    latest_plan_end = max((plan.last_month for plan in installment_plans), default=None)
    installment_history = []
    if latest_plan_end and latest_plan_end >= month:
        span = db.months_between(month, latest_plan_end) + 1
        for offset in range(span):
            bill_month = db.shift_month(month, offset)
            due = commitments.installment_totals(installment_rows, bill_month)
            installment_history.append({
                "month": bill_month,
                "total": due["monthly_cents"],
                "ending": [plan.description for plan in due["finishing_now"]],
            })
    installment_max = max((row["total"] for row in installment_history), default=0)
    for row in installment_history:
        row["width"] = row["total"] * 100 / installment_max if installment_max else 0

    ending_soon_end = db.shift_month(month, 2)
    ending_soon = [plan for plan in installment_plans
                   if plan.last_month >= month and plan.last_month <= ending_soon_end]
    subscriptions_by_bank = {}
    for item in subscription_rows:
        bucket = subscriptions_by_bank.setdefault(
            item["bank"], {"bank": item["bank"], "count": 0, "monthly_cents": 0})
        bucket["count"] += 1
        bucket["monthly_cents"] += item["monthly_cents"]
    subscriptions_by_bank = sorted(subscriptions_by_bank.values(),
                                   key=lambda row: (-row["monthly_cents"],
                                                    row["bank"].casefold()))
    for row in subscriptions_by_bank:
        row["annual_cents"] = row["monthly_cents"] * 12

    current_statements = {
        bank: statement.current_statement(bank=bank) for bank in card_banks
    }
    statement_periods = {
        bank: statement.period_label(statement_month, bank=bank)
        for bank in card_banks
    }
    income_record = db.get_setting_record(OVERVIEW_INCOME_KEY)
    savings_record = db.get_setting_record(OVERVIEW_SAVINGS_KEY)
    income_cents = int(income_record["value"]) if income_record else None
    savings_cents = int(savings_record["value"]) if savings_record else None
    margin_cents = (income_cents - parts["monthly_total"]
                    if income_cents is not None else None)
    has_month_data = bool(transactions or installment_totals["due_count"]
                          or parts["subscriptions"]["count"] or parts["fixed"]["count"])
    regular_card_count = sum(1 for row in transactions
                             if row["amount_cents"] > 0 and not row["is_subscription"])
    component_widths = {}
    if parts["monthly_total"] > 0:
        for key, value in (
                ("card", parts["card_expenses_for_total"]),
                ("installments", installment_totals["monthly_cents"]),
                ("subscriptions", parts["subscriptions"]["monthly_cents"]),
                ("fixed", parts["fixed"]["monthly_cents"])):
            component_widths[key] = value * 100 / parts["monthly_total"]

    return _render(
        request, "overview.html",
        month=month, current_month=current_month,
        prev_month=db.shift_month(month, -1),
        next_month=db.shift_month(month, 1),
        statement_month=statement_month,
        card_banks=card_banks,
        current_statements=current_statements,
        statement_periods=statement_periods,
        cutoff_days={bank: statement.cutoff_day(bank) for bank in card_banks},
        transactions=transactions,
        card_count=len(transactions),
        regular_card_count=regular_card_count,
        card_expenses_cents=parts["card_expenses_for_total"],
        installments=installment_totals,
        plans=installment_plans,
        ending_soon=ending_soon,
        installment_history=installment_history,
        subscriptions=parts["subscriptions"],
        subscriptions_by_bank=subscriptions_by_bank,
        fixed=parts["fixed"],
        fixed_expenses=fixed_rows,
        monthly_total=parts["monthly_total"],
        has_month_data=has_month_data,
        component_widths=component_widths,
        categories=categories,
        spending_history=spending_history,
        income_cents=income_cents,
        margin_cents=margin_cents,
        savings_cents=savings_cents,
        savings_updated=(savings_record["updated_at"] if savings_record else None),
    )


@app.get("/health")
def health():
    return {
        "status": "ok",
        "ocr_engines": ocr.available_engines(),
        "idle_minutes": round(_idle_seconds() / 60, 1),
        "stops_after_idle_minutes": config.IDLE_TIMEOUT_MINUTES or None,
    }
