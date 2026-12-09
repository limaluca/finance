# Financial Overview — Technical Design

Status: Draft — owner approval required before implementation  
Last updated: 2026-12-07

## 1. Approach summary

Add a computation module that reads a consistent database snapshot through a new SQLite `mode=ro` connection and returns a plain, integer-cent report structure. Reuse `commitments.py`, `statement.py`, `merchants.py`, `dedupe.py`, and the existing limit math. Use FastAPI/Jinja for the page, inline SVG for charts, and in-memory standard-library serializers for exports. Add effective-dated income data and a current liquid-cash setting through Settings. Add an optional, explicit snapshot action in Settings so loading Overview stays read-only.

The selected report period is a statement-month key. The current Summary page instead accepts a calendar month and maps card purchases to a bank-specific statement month. Overview will show its own statement-month total plus an explicit bridge to the existing Summary result; the bridge identifies the card statement period and calendar commitment period that cause any difference.

## 2. Alternatives considered

### A. Read through the existing `db.*` helpers

- **Pros:** Minimal code and direct reuse of query functions.
- **Cons:** Existing `db.connect()` invokes schema creation/migration for an existing database. That makes a strict read-only page guarantee difficult and makes the before/after database check ambiguous.
- **Decision:** Do not use for Overview request reads. Add a dedicated read-only connection and focused query adapter. Reuse pure domain calculations after loading rows.

### B. Report from a generated CSV or materialized report file

- **Pros:** Simple export generation and potential speed.
- **Cons:** CSV export contains transactions only; it misses commitments and live settings. A file would go stale and contradict the live/read-only-page requirement.
- **Decision:** Do not use. Generate all representations per request from the database and one report object.

### C. Store snapshots automatically when Overview loads

- **Pros:** Captures data without another owner action.
- **Cons:** Overview would write on GET, violating its read-only requirement, and the capture date may not represent month end.
- **Decision:** Use an explicit snapshot action on Settings, one capture per selected month, recording the capture timestamp. Overview itself never creates or changes snapshots.

## 3. Architecture and component changes

### Files proposed

- `app/db.py`: add a read-only connection helper, income-entry persistence, liquid-cash setting helpers, snapshot storage, and additive idempotent migration.
- `app/overview.py`: read inputs, call domain logic, calculate month coverage/overlaps/analysis, and return a plain `OverviewReport` structure. No HTML or response objects here.
- `app/overview_exports.py`: JSON, CSV ZIP, portable bundle ZIP, and printable HTML response data generated from `OverviewReport`.
- `app/main.py`: Overview GET and export routes, Settings POST routes for income/cash/snapshots, and navigation entry.
- `app/templates/overview.html`, `overview_print.html`: page and print layout. Templates render values only.
- `app/templates/settings.html`: income schedule, liquid cash, and explicit snapshot controls.
- `app/templates/base.html`: new Overview menu link.
- `app/static/style.css`: responsive cards, bounded table scrolling, inline chart styles, print rules.
- `tools/check_overview.py`: deterministic checks using a temporary database and synthetic data.
- `docs/specs/financial-overview/*`, README, glossary, conventions, decision log: finalized after approval and implementation.

### Data flow

```mermaid
flowchart TD
    DB[(SQLite)] --> RO[Read-only connection]
    RO --> LOAD[Overview data loader]
    LOAD --> DOMAIN[commitments / statement / budget / merchants / dedupe]
    DOMAIN --> REPORT[Plain OverviewReport structure]
    REPORT --> HTML[Jinja page and inline SVG]
    REPORT --> JSON[JSON export]
    REPORT --> CSV[CSV ZIP export]
    REPORT --> PRINT[Printable HTML]
    RO --> PORTABLE[Portable data loader]
    PORTABLE --> ZIP[Portable ZIP]
    SETTINGS[Settings POST] --> INCOME[(income_entries)]
    SETTINGS --> CASH[(settings: liquid cash)]
    SETTINGS --> SNAP[(overview_snapshots)]
```

The portable bundle uses the same read-only connection and shares the report metadata, but includes the underlying app datasets requested for migration. It excludes screenshot files and raw OCR text.

## 4. Data model changes

### `income_entries`

Proposed additive table:

| Column | Type | Rule |
|---|---|---|
| `id` | INTEGER primary key | Stable row ID |
| `source_name` | TEXT not null | UI initially offers one source, “Net income”; retained for future extensibility |
| `effective_month` | TEXT not null | ISO `YYYY-MM` |
| `amount_cents` | INTEGER not null | `> 0`, bounded by an approved maximum |
| `created_at` | TEXT not null | UTC ISO timestamp |
| `updated_at` | TEXT not null | UTC ISO timestamp |

Unique constraint: `(source_name, effective_month)`. The month lookup selects the newest effective month `<= target_month` per source, then sums applicable sources. With the initial one-source UI, this yields one value. Months before the earliest entry have no income value.

### Liquid cash

Store a current amount in integer cents and its `as_of` date in `settings` under dedicated keys. Empty means unknown; it is not stored as zero. This represents current liquid cash only and does not create a historical balance series.

### `overview_snapshots`

Proposed additive table:

| Column | Type | Rule |
|---|---|---|
| `snapshot_month` | TEXT primary key | ISO `YYYY-MM`, one snapshot per month |
| `captured_at` | TEXT not null | UTC ISO timestamp; conveys when the snapshot was actually taken |
| `schema_version` | INTEGER not null | Snapshot payload version |
| `payload_json` | TEXT not null | Current installment, subscription, fixed expense, and effective income records in integer cents |

Settings exposes an explicit capture form/action. A repeat capture for the same month returns the existing snapshot and does not overwrite history. If the owner wants correction/overwrite behavior, it needs a separate explicit decision.

### Migration and backup

- Use the existing `SCHEMA` and `_migrate` pattern with `CREATE TABLE IF NOT EXISTS`; migrations must be safe to run more than once.
- Before applying the additive migration to the owner database, use SQLite's backup API to create a private backup outside version control. Never include personal values in command output or repository documents.
- Validate the migration first on a temporary copy of the database, then apply it to the application database after approval.
- Rollback disables new code while retaining income/snapshot tables by default; dropping them would destroy owner-entered history. Restore the backup only if a migration damages data.

## 5. Interfaces and contracts

### Read-only access

Proposed `db.connect_readonly()` opens the configured DB URI with `mode=ro`, sets `sqlite3.Row`, and enables `PRAGMA query_only=ON`. It does not create directories, initialize tables, run `_migrate`, or commit. Overview queries use one connection/transaction for a consistent read.

### Report builder

Proposed interface:

```python
build_report(month: str, *, today: date, conn) -> OverviewReport
```

Input month is validated as `YYYY-MM`. The builder receives the read-only connection and an injectable date, loads rows/settings, invokes the existing pure domain functions, and returns JSON-compatible data with all monetary values in integer cents. It does not write to the connection.

### Settings functions and routes

- `income_for_month(month, conn) -> IncomeValue | None`
- `upsert_income(source_name, effective_month, amount_cents)` through a Settings POST only.
- `delete_income(entry_id)` through a confirmation POST only.
- `liquid_cash(conn) -> CashValue | None` plus Settings-only save/clear handlers.
- `capture_snapshot(month)` through an explicit Settings POST only.

Input uses `parsing.parse_money_input`; storage uses integer cents. Empty, invalid, negative, zero, duplicate effective month, and over-limit values return a Settings error notice without modifying data. The exact upper bound is pending owner approval.

### Export routes

Proposed formats are selected by links/buttons scoped to the current `month` query value:

- `/overview/export/{month}.json`
- `/overview/export/{month}.csv.zip`
- `/overview/print?month=YYYY-MM`
- `/overview/export/{month}.portable.zip`

All report exports call the same builder and attach `Content-Disposition`; file bytes are created in memory. Export failures return a controlled HTTP error and do not create a file on disk.

## 6. Algorithms and rules

### Period mapping

1. Read all configured card banks and each bank's cutoff setting through the read-only connection.
2. Use `statement.current_statement(today, bank="Itaú")` semantics as the unified default anchor because the current Summary handler explicitly uses Itaú as its anchor.
3. For the selected report month, use `statement.statement_period(month, cutoff, bank)` or equivalent bank-specific mapping for every bank. The report shows each actual purchase-date interval.
4. Installment status uses `commitments.plans(rows, month)`; totals use `commitments.installment_totals(rows, month)`. Future plans are “upcoming” and excluded from this month's due amount; they remain in future calendar values.
5. Fixed and subscription schedules are calendar-month commitments keyed to the selected `YYYY-MM`; label them as calendar month even when the card column is statement month.
6. Current/next cycle section uses each bank's current and next statement month, separately from the selected historical/future report month.

### Summary reconciliation bridge

The current `/summary?month=M` uses calendar month `M`, maps its card portion to a statement month derived from today's statement anchor, and uses calendar month `M` for installments/fixed; subscriptions are current monthly definitions. Overview uses selected statement month `M` for card rows and installment schedules, and calendar `M` for fixed/subscription schedules. The report will compute both values from the same loaded rows and display:

- Overview four-part total for `M`;
- Existing Summary-equivalent total for selector month `M`;
- component-by-component bridge, showing the relevant statement-month shift and any overlap rule.

The bridge is arithmetic, not a claim that unlike periods should be equal. At least three months are checked against the actual Summary calculation in the isolated verification suite.

### Overlap candidates

1. Normalize candidate names with `merchants.canonical` followed by `dedupe.merchant_key`.
2. Compare within the same bill/calendar month and require exact integer-cent equality in the first version.
3. For card row vs subscription, fixed expense, or installment description, show exact normalized matches as “match” and related/truncated names as “possible match” only if using an approved similarity rule. To keep version 1 auditable, the initial implementation will use exact normalized merchant equality; broader similarity is a follow-up unless approved.
4. Do not remove a transaction or commitment. Display totals with all sources, candidate overlap value, and a comparison total subtracting each proposed overlap once. A match decision remains “candidate,” not owner-confirmed truth.
5. Marked subscription transactions are shown separately and use their existing `subscription_id`; Summary's existing exclusion is reported in the bridge.

### Duplicate and date confidence

- Reuse `dedupe.Index` for exact and likely transaction pairs. Exact fingerprint is date + canonical/normalized merchant + cents; likely candidates require same date and cents plus related merchant names. List candidates; never delete.
- Flag purchase dates within three days on either side of that transaction bank's cutoff.
- `transactions` has no date-source field. Imports may have a parsed JSON source, but manual date corrections mean a join may be ambiguous. Report “date confidence unavailable” unless a unique, verified import match exists; do not infer a confidence label from OCR alone.

### Coverage and complete statement months

- Build row count, min/max purchase date, cutoff-boundary count, Other share, and positive/negative totals for every statement month.
- Mark current building cycles incomplete.
- Proposed low-coverage candidate rule: at least three historical complete statement months must exist; flag a month below 50% of the median count of up to the latest six complete months. Label it “possible import gap” until the owner confirms completeness.
- Only confirmed complete statement months enter averages and baselines. The initial baseline is the last three complete statement months, with low/center/high equal to min/mean/max. This is an Estimate, not a prediction.

### Repeat charges and subscriptions

- Listed subscriptions come from `subscriptions`; their stored monthly amount is current value only.
- Compare marked/linked card charges using `subscription_id`; compare unlinked transactions by normalized merchant to list definitions.
- Candidate unlisted recurrence requires three charges, amount range within 10% of median, and regular weekly/monthly/annual gaps as specified in requirements. A partial month is not evidence that a service stopped.
- Do not claim historical price changes without snapshots.

### Income, cash, outflow, and scenarios

- `income_for_month` applies the latest effective entry at/before that month for each source. No applicable entry returns `None`; all dependent ratios then carry a `not_assessed` reason.
- Optional extra sources are summed. Only the single “Net income” source editor is exposed in v1.
- Liquid cash is a current amount. Runway is cash divided by the complete-month essential spending floor; if the floor is zero/missing or cash is unset, show “Not assessed.”
- Twelve-month calendar starts at the current statement anchor month and includes that month plus eleven future months. Installments are exact facts; subscriptions/fixed values use current definitions and are labeled as current-value facts; variable spending uses the recent-complete-month range and is labeled Estimate.
- Income-drop cases: 20% lower income over the calendar; 100% income interruption for three and six months. Cost shock: one month's essential spend once. Inflation stress case: 5% annually, clearly marked as an illustrative user-adjustable assumption, not an inflation forecast. Extra saving case: owner-entered monthly amount, accumulated with no growth or interest assumed.
- Every future month computes income less outflow; with liquid cash, compute the first month where cumulative balance falls below zero. Flexible categories are shown as possible adjustment areas; essentials are not proposed for cuts absent specific evidence.

### Budget and spending limit

`budget.current()` reads settings and transaction totals using writable DB helpers. Refactor a pure calculation boundary (or expose a constructor accepting already-read settings/spending) so Overview can reuse its day/remaining/per-day formulas with data loaded through the read-only connection. Compare against `budget.current()` using a disposable database in tests.

### Charts and exports

- Render inline SVG strings from the report object; no static chart files, CDN, or browser chart library.
- Each SVG is accompanied by a table and prose takeaway in HTML. JSON and CSV ZIP carry the same values/series.
- JSON includes `schema_version`, generated UTC time, app version, month, effective income/cash, all table data, chart series, findings with labels, overlap/exclusion ledger, and not-assessed reasons.
- CSV ZIP uses UTF-8 with BOM for spreadsheet compatibility, comma delimiter, ISO dates, integer cents and currency code as separate fields; the data dictionary documents units. Text fields beginning with spreadsheet formula characters are escaped in CSV only.
- Portable ZIP contains the versioned report JSON and normalized application data tables requested by the owner; it excludes OCR text, imported image binaries, PID/log files, and credentials. It includes income/cash and relevant statement settings, clearly marked as sensitive.
- Printable HTML uses the same report object and print CSS to hide navigation/export controls and add page breaks. Browser printing handles PDF output.

## 7. Error handling strategy

- Invalid month query: redirect to default month with a notice or return 400 on exports; use one consistent policy across routes.
- Missing or unreadable DB: controlled error page; no schema creation or migration attempt.
- Missing inputs: structured `not_assessed` objects with reason and Settings link.
- Export errors: 500 response without writing temporary or persistent files.
- Settings validation errors: preserve form state where practical and show a clear notice; no partial write.
- Snapshot already exists: show existing capture timestamp; do not overwrite.

## 8. Testing strategy

No conventional test framework exists. Add an executable `tools/check_overview.py` using `tempfile` SQLite DBs and synthetic amounts/dates; never point it at the real DB. Keep parser regression checks separate in `tools/check_parsers.py`.

| Test area | Coverage |
|---|---|
| Pure unit | Effective-income lookup boundaries, cents parsing/validation, overlap matching, coverage thresholds, scenario math, installment arithmetic using `commitments.py` |
| DB/migration | Empty schema; migration twice; income uniqueness; snapshot idempotency; seed synthetic rows; verify no financial table writes on report GET |
| Page integration | Empty state, selected past/future months, period labels, Summary bridge, phone CSS assertions/viewport, menu link |
| Exports | Compare every export's numeric values to report object; parse CSV ZIP; JSON schema/version; UTF-8 Portuguese fixture; missing income has `null`/not-assessed, never zero |
| Real data verification | After backup and approval, compare three statement months to Summary; compare three installment plans; five cutoff-boundary rows; measure response time without logging values |

The page data structure is the source for HTML and report exports. Portable bundle tests separately verify expected dataset files and row counts.

## 9. Observability

- Do not log money, merchant names, income, cash, or full query payloads.
- Measure route duration and output byte size without recording report values.
- Return an internal report schema version to identify future export changes.
- Render snapshot capture timestamp and database-derived source coverage on the page.

## 10. Security and privacy

- Use SQLite read-only mode for all Overview GET and export reads. No network requests.
- Stream exports in memory; no report artifact is saved under the repository or app data folder.
- Give downloaded files clear names and a single warning on the export control that they contain unprotected personal financial data after download.
- Portable bundle excludes screenshot images, OCR/raw lines, `imports.raw_text`, and authentication material.
- The application is currently local-only and has no login. Export routes must follow future app-wide authentication middleware.
- Snapshot and income data are sensitive; they remain in SQLite and are not copied into committed docs/tests.

## 11. Rollout and rollback

1. Make a private SQLite backup after approval and before migration.
2. Run migration and all feature checks on a temporary copy of the database.
3. Add Settings income/cash/snapshot controls, then computation, page, and exports in small slices.
4. Verify three months of Summary reconciliation, three plans, and five cutoff-boundary cases on the owner's data; keep all personal figures out of logs and repository docs.
5. Restart via existing app lifecycle only after the owner approves implementation and verification.
6. Rollback code without dropping entered income/snapshot tables. If schema corruption occurs, stop the app and restore the private backup after owner review.

## 12. Technical risks and open decisions

- The current Summary uses mixed periods; its matching total requires a visible period bridge. Owner approval of this behavior is required.
- A current statement month can differ between banks. Itaú is proposed as the unified anchor because current Summary uses it; page labels every bank's own current month.
- Exact merchant normalization can miss descriptors or collide. The page reports candidates and exposes both totals; no automatic suppression.
- No stored date-source field means near-cutoff rows cannot always be assigned confidence.
- Manual snapshots may occur mid-month. `captured_at` will be shown and the snapshot must not be described as a month-end value unless captured then.
- Report response time target is unverified until measured on actual app data.
- Proposed max amount cap and low-coverage threshold need owner approval.

## 13. Decisions requested

1. Approve or revise requirements `docs/specs/financial-overview/requirements.md`.
2. Confirm the proposed Summary reconciliation bridge when selected periods differ.
3. Confirm the explicit, once-per-month snapshot action in Settings; Overview GET remains read-only.
4. Confirm the proposed technical amount cap and 50%-of-six-month-median coverage warning threshold, or provide alternatives.

