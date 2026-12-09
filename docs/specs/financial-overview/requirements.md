# Financial Overview — Requirements

Status: Draft — owner review required before implementation  
Owner: Finance app owner  
Last updated: 2026-12-07

## 1. Summary

Add a live, read-only `/overview` page to the existing finance app. It summarizes card spending by statement month alongside installment schedules, subscriptions, fixed expenses, income, and optional liquid cash. The page explains coverage, overlaps, uncertainty, and the difference from the existing Summary calculation. It provides on-demand JSON, CSV ZIP, printable HTML, and portable-data ZIP exports. It does not provide investing content.

## 2. Background and problem

The existing Summary combines card purchases grouped by statement cycle with calendar-month commitments. Spending history alone omits manually maintained installment plans, subscription definitions, and fixed-expense ticks. The owner needs one place to understand current and future commitments, coverage gaps, and the remaining cash margin without changing financial records.

Current implementation facts verified from code and the local database:

- Routes are synchronous FastAPI handlers in `app/main.py`; pages render Jinja templates through `_render` and share navigation in `app/templates/base.html`.
- SQLite schema is declared and migrated from `app/db.py`. There is no separate migration framework. Existing read helpers call `db.connect()`, which runs migration setup on an existing database.
- The relevant tables are `transactions`, `installments`, `subscriptions`, `fixed_expenses`, `fixed_expense_payments`, `merchant_rules`, and `settings`.
- `transactions` stores `occurred_on`, `merchant`, `amount_cents`, `currency`, `category`, `bank`, `is_subscription`, `subscription_id`, `import_id`, and other import metadata. It has no persisted date-source confidence field.
- `installments` stores monthly cents, total installment count, first month, bank, and currency. `app/commitments.py` derives month-specific state.
- `subscriptions` are separate definitions, and marked transaction rows can link through `subscription_id`.
- `fixed_expense_payments` stores per-month paid ticks. Fixed amounts are not historically versioned.
- Category corrections are stored in `merchant_rules`; app settings use the `settings` table.
- `finance export FILE.csv` exports transactions only.
- Current statement cutoff behavior is bank-specific. Code defaults are Inter day 22 and Itaú day 8; the local database contains bank-specific saved values. Cycle mapping differs by bank.
- The existing Summary selector is calendar-month based; card spending is mapped to a statement month while installments/fixed expenses use the selected calendar month and subscriptions are monthly definitions. Overview must make its comparison with Summary explicit.
- Subscription-marked card rows are omitted from ordinary card spending in Summary, then listed subscription commitments are added. This is an existing partial overlap rule, not a general reconciliation of all four data sets.
- There is no income or liquid-cash setting today.
- The project has no pytest/unittest suite or `tests/` directory. `tools/check_parsers.py` is the current executable regression check.

## 3. Goals

- G1. Present all available spending and commitment data for a selected report month, with period types stated clearly.
- G2. Show installment schedules and the next twelve months of known commitments, with any projection assumptions labeled.
- G3. Add effective-dated net-income entries and an optional current liquid-cash value in Settings.
- G4. Show suspected overlaps, duplicate candidates, coverage gaps, and missing data without silently deleting or suppressing records.
- G5. Make page values and exports derive from one report data structure.
- G6. Keep Overview reads read-only, local, responsive, accessible, and consistent with the app's Windows 98 style.
- G7. Provide an optional monthly snapshot mechanism for the commitment lists and income values.

## 4. Non-goals

- NG1. No investing analysis or investment-related content in the page or its exports.
- NG2. No server-side PDF dependency; printable HTML is used with the browser's print-to-PDF feature.
- NG3. No network calls, CDN assets, frontend framework, or build step.
- NG4. No automatic edits, deletion, reclassification, or de-duplication of financial rows from Overview.
- NG5. No inference that missing income, balances, debt, insurance, tax, or payments are zero.
- NG6. No historical amount trend for subscriptions, installments, or fixed expenses unless a snapshot exists for the relevant period.

## 5. Users and scenarios

- As the owner, I want one page to see spending and commitments so I can understand the bill and monthly cash margin.
- As the owner, I want to navigate past and future statement months and see installment plans fall off at their scheduled end.
- As the owner, I want to enter income and available cash in Settings and have the page use the current effective values on the next request.
- As the owner, I want to inspect overlaps and export my data without sending it outside the machine.

## 6. Functional requirements

| ID | Requirement (EARS) | Priority |
|---|---|---|
| FR-1 | When the owner opens `/overview`, the system shall render a page linked from the shared menu using the app's server-rendered Jinja conventions. | MUST |
| FR-2 | When no month is selected, the system shall select the current statement month anchored to the app's current Itaú default, while showing the current month for each bank separately. | MUST |
| FR-3 | When a month is selected, the system shall show card purchases for that bank's statement month and installment schedules for that selected bill month, while labeling calendar-month commitments separately. | MUST |
| FR-4 | When computing installment state, the system shall use `commitments.plans` and `commitments.installment_totals`, including start, active, last, finished, remaining count, and remaining value. | MUST |
| FR-5 | For each report month, the system shall show card spending, installment bills, subscription commitments, fixed expenses, shares, a total, and a reconciliation bridge to the existing Summary result for the corresponding selector value. | MUST |
| FR-6 | When Summary and Overview periods differ, the system shall show the period mapping and arithmetic difference rather than imply the totals are directly equal. | MUST |
| FR-7 | When a card purchase matches a commitment by normalized merchant and exact amount in the same report month, the system shall list the candidate and show totals with and without the overlap; it shall not silently suppress either record. | MUST |
| FR-8 | When a marked subscription transaction is linked to a subscription, the system shall show the link and identify that Summary already excludes the marked transaction from ordinary card spending. | MUST |
| FR-9 | When the report finds possible card bill payments or transfers, it shall list the evidence and exclude only confirmed bill payments from spending; uncertain rows shall remain visible and be marked for owner review. | MUST |
| FR-10 | When a negative transaction is included, the system shall treat it as a credit reducing spending and shall not treat it as income. | MUST |
| FR-11 | When duplicate candidates are examined, the system shall reuse `dedupe.Index` rules, list exact and likely candidates, and never delete rows. | MUST |
| FR-12 | When rendering category analysis, the system shall show total, share, monthly figures for complete statement months, top merchants, and the share assigned to Other. | MUST |
| FR-13 | When dates fall within three calendar days of a bank cutoff, the system shall flag them. It shall state that persisted transaction rows do not retain date-source confidence. | MUST |
| FR-14 | When displaying coverage, the system shall show statement-month row counts, covered dates, partial/incomplete indicators, cutoff-near rows, and Other share. Any threshold used to flag an unusually low row count shall be disclosed. | MUST |
| FR-15 | When rendering installments, the system shall show every plan, bank, amount, total/current/remaining installments, remaining value, first/last month, and status; it shall also show remaining-month outflow, plan end markers, freed monthly amount, peak month, future starts, recent starts, and bank concentration. | MUST |
| FR-16 | When rendering fixed expenses, the system shall show current amounts, monthly total, commitment share, current paid/pending state, tick history, months ending with pending rows, and never-ticked rows. | MUST |
| FR-17 | When rendering subscriptions, the system shall show monthly/yearly totals by bank, and compare listed subscriptions with linked/marked card charges and unlisted repeat-charge candidates. | MUST |
| FR-18 | When calculating fixed-cost load, the system shall show installments, subscriptions, fixed expenses, and unlisted recurring candidates separately, with totals both before and after identified overlap. | MUST |
| FR-19 | When income is configured, the system shall use the income entry with the latest effective month less than or equal to the month being reported. It shall use this value for cash flow, ratios, calendar, and scenarios. | MUST |
| FR-20 | When no income entry applies to a month, the system shall show “Not assessed” for income-derived values and link to Settings; it shall not substitute zero or carry a value backward. | MUST |
| FR-21 | When the owner edits income in Settings, the system shall accept one named net-income line with an effective month, parse the app's supported amount formats, reject invalid/nonpositive/over-limit amounts, and prevent duplicate source/month entries. | MUST |
| FR-22 | When income entries are added, edited, or deleted, the system shall reflect the change on the next page request without restart. Deleting requires confirmation. | MUST |
| FR-23 | When liquid cash is configured, the system shall use that current amount for runway and scenarios; when absent, those values shall be “Not assessed.” | MUST |
| FR-24 | When building the twelve-month calendar, the system shall include the selected/current statement month and next eleven months, exact installment schedules, current subscription/fixed amounts, effective income, and an estimated variable-spending range based on recent complete statement months. | MUST |
| FR-25 | When showing the current cycle, the system shall show current and next statement months so far and reuse `budget.current` semantics for any spending limit; it shall not add a new forecast. | MUST |
| FR-26 | When showing safety margin and scenarios, the system shall compute emergency-fund tiers and runway from the essential-spending floor and configured liquid cash, and mark missing inputs as “Not assessed.” | MUST |
| FR-27 | When showing forecasts/scenarios, the system shall label each as Estimate and disclose assumptions for income reduction, temporary income loss, one-month essential cost shock, inflation, and optional extra monthly saving accumulated with no growth or interest assumed. | MUST |
| FR-28 | When showing vulnerability and saving opportunities, the system shall separate Fact, Estimate, and Suggestion; unsupported risks shall say “Not assessed” with the missing input. | MUST |
| FR-29 | When any report section is rendered, it shall state its month type, coverage period, and confidence limitation. | MUST |
| FR-30 | When an overview request is served, it shall read all report inputs without writing to transactions, plans, subscriptions, fixed-expense definitions/ticks, category rules, or settings. | MUST |
| FR-31 | When an export is requested, the system shall generate JSON, CSV ZIP, printable HTML, or a full portable-data ZIP on demand from the same structure used by the page, without saving the export file on the server. | MUST |
| FR-32 | When JSON is exported, it shall include a schema version, generation time, selected month, income used, app version/commit when available, findings/labels, tables, chart series, settings, and “Not assessed” reasons, plus a data dictionary. | MUST |
| FR-33 | When CSV ZIP is exported, it shall contain month-by-month data, installments, calendar, fixed expenses/ticks, subscriptions, categories, merchants, coverage, and a data dictionary, with ISO dates, integer cents, and documented UTF-8/comma-delimited files. | MUST |
| FR-34 | When portable-data ZIP is exported, it shall contain normalized CSVs for transactions, installments, subscriptions, fixed expenses/ticks, category rules, report-relevant settings, snapshots, and a data dictionary. It shall exclude screenshot images and raw OCR text. | MUST |
| FR-35 | When an export control is shown, the page shall disclose that downloaded files contain personal financial data and are not protected after download. | MUST |
| FR-36 | When the owner requests a monthly snapshot from the approved snapshot control, the system shall store the current installment, subscription, fixed-expense, and income values once per snapshot month without changing the underlying records. | MUST |
| FR-37 | When a month is incomplete or has too few rows, the system shall mark it partial and exclude it from complete-month averages. | MUST |
| FR-38 | When rendering charts, the system shall provide inline/server-generated SVG with title, axis labels/units, a takeaway, and an equivalent accessible data table. | MUST |
| FR-39 | When viewed at 360–430 px viewport width, the page shall not cause whole-page horizontal scrolling; wide tables may scroll inside a bounded container. | MUST |
| FR-40 | When no data exists, the page and exports shall render valid empty states without crashing or representing missing figures as zero. | MUST |
| FR-41 | When returning report data, the system shall use no network resources and shall not log personal financial values. | MUST |
| FR-42 | When a later login is added to the app, Overview and all export routes shall follow the same authentication requirement as other pages. | MUST |

## 7. Business rules and decision tables

### Statement periods

- Use `statement.cutoff_day(bank)` and `statement.statement_for_date` semantics, not a universal cutoff rule.
- Current saved settings are bank-specific. As observed during discovery, Inter and Itaú have different cutoff days. The Overview displays the active cutoff for every bank.
- A unified selected report month is evaluated independently for each bank using that bank's cycle.
- The current-building month is anchored to Itaú, matching current app defaults. The page also displays each bank's own building month.
- Purchases near the cutoff (within three days before or after) are shown as boundary-sensitive.
- The current building statement is incomplete; it is excluded from complete-statement averages.

### Overlaps and credits

- Candidate overlap: same normalized/canonical merchant, exact amount in cents, and same selected statement month (for card rows) or calendar commitment month (for fixed monthly rows). Subscription and installment descriptions may not be identical to card merchant descriptors; unmatched cases remain candidates for human review rather than being inferred away.
- No row is suppressed from raw subtotals. Show source totals, candidate overlap total, and adjusted comparison total.
- Negative card rows reduce net spending. Bill payment/transfer candidates are listed separately; only confirmed bill payments are excluded.
- Repeat charge candidates: same normalized merchant, amounts within 10%, and spacing consistent with weekly (6–8 days), monthly (24–38 days), or annual (330–400 days) recurrence; require at least three occurrences. These are estimates for review, not proof of a subscription.

### Complete months and baseline

- Proposed recent variable-spend baseline: last three complete statement months; range is their minimum to maximum and center is their arithmetic mean.
- A month is incomplete if it is the current building month, has no confirmed full-cycle indicator, or is below half the median row count of the latest six complete statement months. The half-median rule is a draft threshold for owner review.
- The first/last date and number of rows are displayed. No month is called complete solely because it has many rows.

### Income and cash

- Income is a net monthly amount with an effective month. The latest entry on or before a target month applies. Months before the earliest entry have no applicable income.
- One source is exposed in the UI. The proposed data model includes a source key so adding multiple sources later does not require a schema rewrite.
- Liquid cash is a current value, not a historical balance. Historical runway cannot be reconstructed from it.
- Values are integer cents; amounts use the existing parser and BRL formatting. A maximum accepted value must be finalized during design approval.

### Fact/Estimate/Suggestion labels

- Fact: computed directly from stored rows/settings or a reused app function.
- Estimate: computed with a stated matching rule or scenario assumption.
- Suggestion: an optional action for the owner, with effort and quality-of-life trade-off.
- Missing, unavailable, or ambiguous data is “Not assessed,” with the reason and next action.

## 8. Acceptance criteria

- AC-1 (FR-1): Given the app menu, when the owner selects Overview, then `/overview` renders using the shared app layout.
- AC-2 (FR-2–FR-3): Given multiple banks with different cutoffs, when Overview opens or a month is selected, then it shows per-bank cycle labels and uses each bank's own statement mapping.
- AC-3 (FR-4, FR-15): Given active, upcoming, last, and finished installment plans, when a month is selected, then all statuses and remaining arithmetic match `commitments.py`.
- AC-4 (FR-5–FR-8): Given card purchases and commitment definitions, when a month has exact or marked subscription overlaps, then raw and adjusted totals and the Summary comparison bridge are visible.
- AC-5 (FR-9–FR-11): Given transfer, refund, exact duplicate, likely duplicate, and unrelated rows, when the report is generated, then only confirmed bill payments are excluded, refunds reduce spending, and candidate duplicates remain visible.
- AC-6 (FR-12–FR-18): Given categorized transactions and all commitment datasets, when Overview renders, then category shares, merchant tables, fixed tick history, subscriptions, overlap-adjusted fixed-cost load, and installment runout are complete and labeled by period.
- AC-7 (FR-19–FR-23): Given effective-dated income and optional cash settings, when a value is added/edited/deleted, then the next Overview request reflects the correct month-specific values; missing values produce “Not assessed.”
- AC-8 (FR-24–FR-27): Given a known month and scenario inputs, when the calendar/scenarios render, then installment totals match plan schedules, projections are labeled Estimate, and extra-savings accumulation assumes no growth or interest.
- AC-9 (FR-29–FR-30): Given a before/after database copy, when `/overview` is requested, then financial table contents and settings are unchanged.
- AC-10 (FR-31–FR-35): Given the same selected month, when each export is downloaded, then its figures equal the page's data structure and the file is generated without persistent server-side storage.
- AC-11 (FR-36): Given a month without a snapshot, when the snapshot action is confirmed, then one immutable snapshot is stored and underlying financial tables remain unchanged.
- AC-12 (FR-37–FR-40): Given empty, partial, and phone-width cases, when the page is rendered, then it shows explicit gaps, no false zeros, accessible chart tables, and no whole-page horizontal overflow.
- AC-13 (FR-41–FR-42): Given a request with network disabled or future auth middleware enabled, when page/export routes are accessed, then no external resource is needed and authorization matches other routes.

## 9. Edge cases and error handling

- No transactions, no plans, no subscriptions, no fixed expenses, no income, no cash, no rules, or no snapshot history.
- Month before the first income entry, month between entries, and future-effective income.
- Duplicate income effective month, invalid month, zero/negative/oversized value, Brazilian and dot-decimal input.
- Statement day beyond the length of a short month; bank-specific cutoffs; bank with no explicit setting.
- Several banks assigning different cycle dates to the same selected month.
- Subscription amount differs from the imported charge; merchant canonicalization truncates or broadens identity.
- Recurring charge cadence/amount does not meet the candidate rule; do not infer cancellation from absence in a partial month.
- Fixed expenses with no tick history, deleted definitions with historical ticks, and month with all items pending.
- Installment plan starts after selected month, ends on selected month, or finished before selected month.
- Refund, bill-payment candidate, same-day purchase repeat, and likely duplicate.
- Export with Portuguese merchant text; ZIP creation failure; invalid export format; large data volume.
- Database is locked, unreadable, or older than required schema. Read-only page must show a controlled error and must not attempt a migration.

## 10. Data requirements

- Read: `transactions`, `installments`, `subscriptions`, `fixed_expenses`, `fixed_expense_payments`, `merchant_rules`, and selected keys from `settings`.
- New: `income_entries` table with source name, effective month, integer-cent net income, and audit timestamps; unique `(source_name, effective_month)`; amount greater than zero.
- New: optional liquid-cash setting stored separately from transactions and labeled current/as-of.
- New: `overview_snapshots` table with unique snapshot month, capture timestamp, and a versioned data payload for current commitment/income amounts.
- Overview GET and all export GET routes are read-only. Income/cash changes occur only on Settings POST routes. Snapshot writes occur only through a separate explicit POST control, not page view or export.
- Exports are generated in memory and streamed; no generated report file is retained on disk.
- Existing transaction data is not backfilled or modified.

## 11. Non-functional requirements

| ID | Category | Requirement |
|---|---|---|
| NFR-1 | Read-only | Page/export reads must use a SQLite read-only connection and must not invoke schema migrations. |
| NFR-2 | Privacy | No personal monetary values in logs or committed fixtures; no network requests; export warning explains post-download exposure. |
| NFR-3 | Performance | Measure request time on the owner's database. Target p95 under 1 second for HTML and under 2 seconds for JSON/CSV generation; report actual timings. |
| NFR-4 | Accessibility | Each chart has a title, axes/units, a takeaway, and an equivalent data table; do not rely on color alone. |
| NFR-5 | Responsive | At 360–430 px, no whole-page horizontal overflow; wide tables scroll within their own container. |
| NFR-6 | Compatibility | Use existing FastAPI, Jinja, SQLite, CSS, and standard-library ZIP/SVG generation; no new dependency without separate owner approval. |
| NFR-7 | Determinism | Given identical database/settings/time, report numbers and exports are identical apart from generation metadata. |

## 12. Dependencies and impact

- Routes/menu: `app/main.py`, `app/templates/base.html`.
- Report computation: proposed `app/overview.py` and reusable database read-only helpers in `app/db.py`.
- Domain rules: `app/commitments.py`, `app/statement.py`, `app/budget.py`, `app/merchants.py`, `app/dedupe.py`.
- UI: proposed `app/templates/overview.html`, print template, and responsive/print CSS in `app/static/style.css`.
- Settings and migrations: `app/main.py`, `app/templates/settings.html`, `app/db.py`.
- Exports: proposed `app/overview_exports.py` or equivalent, plus JSON/CSV/ZIP tests.
- Tests: new isolated executable checks under `tools/`, aligned with current project practice.
- Documentation: README, conventions, glossary, decision log, requirements/design/tasks.

## 13. Risks and mitigations

- **Premortem:** Most likely six-month failure is a misleading total caused by a statement/calendar mismatch, an incomplete import month, or a card charge counted again as a commitment. Mitigation: period labels, per-bank cycle logic, coverage flags, overlap candidates, and Summary reconciliation bridge.
- Statement cycles differ by bank; use the app function and test bank boundaries.
- Existing read helpers trigger migrations; add a true read-only connection path and verify database equality before/after.
- `date_source` is absent from saved transactions; never claim confidence from parsed imports unless an unambiguous match exists.
- Commitment amounts have no history; no price trends before snapshots exist.
- Monthly snapshots can capture a changed amount at the wrong point in the month; make snapshot timing explicit and store capture timestamp.
- Overlap matching may miss descriptor variants or match coincidental same-price purchases; show candidates and both totals without automatic deletion.
- A single income line cannot reveal income-source concentration or stability; mark those risks not assessed.
- Current Summary uses mixed time bases; show the exact bridge rather than claiming identical totals.
- Export files contain sensitive data; stream only on demand and warn before download.

## 14. Assumptions

- **Confirmed by owner (default answers):** `/overview` and “Overview”; income is one net monthly line; optional current liquid cash is included; snapshots are wanted; inline SVG and no new dependency; all card banks/history included; overlap candidates are shown both ways; the full portable bundle is included with JSON, CSV ZIP, and printable HTML.
- **Unconfirmed for approval:** Itaú remains the anchor for the default report month; use bank-specific current cutoff settings rather than the amendment's universal day 21; use the proposed three-complete-statement-month baseline and 50%-of-six-month-median low-coverage threshold; snapshot is explicit and user-triggered from Settings; exact maximum input amount; current Summary comparison is shown as a bridge when periods differ.

## 15. Open questions

The owner accepted defaults for Section 14. The following technical/product assumptions remain for approval with the requirements/design:

1. Confirm the bank-specific cycle rules already implemented, including the current cutoff settings, over the amendment's simplified day-21 description.
2. Confirm that Summary reconciliation should show a labeled arithmetic bridge when its calendar/statement periods differ from Overview.
3. Confirm the snapshot action and timing: explicit capture from Settings, once per month, with no snapshot write on Overview GET.
4. Confirm a maximum allowed income/liquid-cash value. Proposed technical cap is R$ 10,000,000.00 per month/value, to reject malformed inputs without affecting ordinary use.

## 16. Change log

| Date | Change | Reason |
|---|---|---|
| 2026-12-07 | Initial draft | Owner accepted the clarification defaults; code/database mismatches recorded for review. |
