# Codebase Conventions

Last reviewed: 2026-12-28

## Development workflow (required)

Every bug fix, improvement or enhancement follows these steps before it is
released to the user:

1. Make the change without touching the live personal database; automated checks
   run against disposable temporary databases.
2. Add or update an executable regression check for the changed behavior in the
   matching `tools/check_*.py` suite. The new check should fail without the fix.
3. For templates and UI scripts, verify the rendered page contains the markup and
   script, then exercise the interaction itself in a browser (click the buttons
   and checkboxes, confirm the state changes and check the console for errors). A
   substring check alone is not enough when JavaScript is involved.
4. Run `./bin/finance check` and require every suite to pass.
5. Restart the app (`./bin/finance restart`; restart the bot too when it is
   affected) and verify the live page or endpoint.
6. Only then report the change as ready, stating what was tested.

## Structure and architecture

- This is a local-first personal finance web app. `app/main.py` is the FastAPI entry
  point and route/controller layer. It wires page handlers to domain modules and
  Jinja templates.
- `app/` contains the application: business rules (`dedupe.py`, `categorize.py`,
  `merchants.py`, `commitments.py`), parsing (`parsing.py`, `statement_parser.py`,
  `wallet_parser.py`, `notification_parser.py`), persistence (`db.py`), OCR adapters
  (`ocr/`), and UI assets (`templates/`, `static/`). This is a small modular
  monolith, with some route and orchestration logic concentrated in `main.py`.
- `tools/` contains command-line utilities and the repeatable parser/rule checks.
  `docs/` contains operational and development documentation. `bin/finance` is
  the local lifecycle CLI; `run.sh` starts a development server.
- The browser flow for screenshot imports is routed through upload and review/save
  handlers in `app/main.py`, rendered by `app/templates/upload.html` and
  `app/templates/confirm.html`.
- Pages use synchronous FastAPI handlers in `app/main.py`, call database/domain
  functions, and render Jinja templates through `_render`. Navigation is the
  shared icon menubar in `app/templates/base.html` (inline SVG icons in
  `_icons.html`, brand header with “Minhas Finanças”); Férias and Importar CSV
  live under Configurações → Recursos secundários. Styles are in
  `app/static/style.css` and `app/static/themes/`. There is no client framework
  or asset build step.
- Summary, installments, fixed expenses, and subscriptions are implemented in
  `app/main.py` and their corresponding templates. Installment math is in
  `app/commitments.py`; statement-cycle mapping is in `app/statement.py`; the
  spending limit is in `app/budget.py`.
- Business rules should remain in focused modules (for example, duplicate matching
  in `app/dedupe.py`, money-flow layout in `app/flow.py`, theme selection and
  validation in `app/themes.py`); SQL and database access belong in `app/db.py`;
  rendering belongs in Jinja templates and `app/static/style.css` / `app/static/themes/`.
- The web app has three selectable themes stored in the existing `settings` table
  (`app_theme`): `calm` (default), `pixel`, and `win2001`. `style.css` holds shared
  structure and CSS tokens whose defaults reproduce Windows 2001; `themes/calm.css`
  and `themes/pixel.css` override tokens (and a few structural rules). Keep new UI
  components token-driven so all three themes stay usable.

## Data and boundaries

- Persistence is SQLite. Tables and schema setup are declared in `app/db.py` and
  initialized at application startup; no separate migration framework was found.
- Table and column names use `snake_case`. Main entities include `transactions`,
  `imports`, `installments`, `subscriptions`, `fixed_expenses`,
  `fixed_expense_payments`, `merchant_rules`, and `settings`. Transaction import
  provenance is represented by `import_id`; marked subscription charges can link
  to a subscription through `subscription_id`.
- Monetary values are stored as integer cents. Dates use ISO calendar-date strings;
  import metadata stores an ISO timestamp.
- Parsing modules turn OCR/text into application values. Route handlers validate
  form input and coordinate persistence. Jinja templates format values through
  helpers registered in `app/main.py`.
- Itaú has two independent screenshot readers in `app/itau_parser.py`: the dated
  purchase list and the card timeline. Timeline dates apply to following rows;
  rows marked `Cancelada` are omitted before review/save. Keep both layouts enabled.
- The app copies uploaded screenshots to its local data directory and serves an
  import image through an application route.

## Code style and runtime

- Python 3.11+ is documented as supported. The web framework is FastAPI, with
  Starlette request/upload types, Uvicorn, and Jinja2. Browser behavior is plain
  JavaScript and CSS; no frontend build system is present.
- Python modules and functions use `snake_case`; classes use `PascalCase`; constants
  use uppercase names. Types are added to many public functions and data structures.
- Dependencies are pinned in `requirements.txt`. No formatter, linter, or type-checker
  configuration was found in the repository.
- Route errors generally become redirect query notices or HTTP responses. Database
  access uses SQLite connections from `app/db.py`; there is no general logging
  framework configured in the inspected app code.
- Runtime paths and settings are centralized in `app/config.py`; secrets are not a
  normal part of this local-only application.

## Quality and checks

- No dedicated `tests/` directory or conventional pytest/unittest suite was found.
  `tools/check_parsers.py` is the existing executable regression check for parser,
  merchant, categorization, and duplicate behavior.
- Run the focused/full available rule check with `bin/finance check` (or
  `.venv/bin/python tools/check_parsers.py` when the environment already exists).
- `bin/finance` manages the server and invokes the check script. `./run.sh` starts
  Uvicorn for development. No CI workflow was found in the repository inventory.
- Database-dependent behavior should be checked against a disposable database copy
  or isolated fixture, not by introducing unreviewed records into the personal DB.

## Current page and data behavior

- `/summary` is server-rendered by `app/main.py` and
  `app/templates/summary.html`. It selects a calendar month, maps card purchases
  through bank-specific statement rules, and combines card expenses with
  calendar-month installments, listed subscriptions, and fixed expenses. Marked
  subscription transactions are excluded from ordinary card expense totals.
- `/overview` reuses the four-part Summary calculation and renders its compact
  proof-of-concept view in `app/templates/overview.html`. Its optional income and
  savings values are stored in `settings`, edited from Settings, and displayed in
  integer-cent formatting. Its `Fluxo do mês` section comes from `app/flow.py`:
  income → expenses + monthly leftover → card categories, installments,
  subscriptions and fixed expenses; without income it starts at the month total.
- `/installments` uses `commitments.plans` and
  `commitments.installment_totals` for status, current installment, remaining
  count, and remaining value. Plans are anchored by `first_month` and
  `total_installments`.
- `/fixed` loads expense definitions and per-month paid ticks through
  `db.list_fixed_expenses(month)`. `/subscriptions` displays definitions and
  can show card charges explicitly linked to a subscription.
- `statement.cutoff_day` reads per-bank settings and has bank-specific defaults:
  Inter 22 and Itaú 8. Cycle mapping differs by bank.
- `db.connect()` runs schema setup/migration on an existing database before
  yielding a connection. Any strictly read-only reporting path must account for
  that instead of assuming each existing `db.*` reader is read-only at the SQLite
  connection level.
- `transactions` has no persisted date-source/confidence column. Imports retain
  OCR and parsed JSON, but an edited transaction may no longer be safely
  attributable to its original inferred date.

## Health signals

- `app/main.py` is a large module containing route orchestration for several finance
  areas; keep new business rules out of it where a focused domain module exists.
- The repository relies on a hand-maintained executable check script rather than a
  standard test framework, so new rule cases must be added to that check and the
  documented regression plan.
- Overview/settings checks live in `tools/check_overview.py` and run through
  `bin/finance check` alongside parser checks, using a temporary database.
- Duplicate matching, date inference, categorization, and merchant canonicalization
  are consequential import rules. Their behavior should have deterministic examples
  and user-facing explanations where the system flags uncertain matches.

## Patterns to follow

- Keep domain decisions in small modules and call them from route orchestration.
- Keep database statements and row-to-domain loading in `app/db.py`.
- Use integer cents and ISO dates at persistence and form boundaries.
- Preserve import provenance when displaying or reviewing imported transactions.
- Add new deterministic rule examples to `tools/check_parsers.py` and
  `docs/EXPENSE_RULE_REGRESSION_PLAN.md` when changing import rules.
- Match the existing server-rendered Jinja and plain CSS/JavaScript UI approach.

## Patterns to avoid or migrate away from

- Do not add business rules directly to templates or route handlers when they belong
  in a domain module.
- Do not use floating-point values for currency.
- Do not treat an inferred or missing date as confirmed duplicate evidence.
- Avoid adding more unrelated responsibilities to `app/main.py`.
- Do not test import behavior by writing experimental rows into the live finance DB.

## Product and design context

- `PRODUCT.md` records durable product truth, users, constraints and principles.
- `DESIGN.md` records the visual system and its three themes (Calm default,
  Pixel, Windows 98); `.impeccable/design.json` is its machine-readable sidecar.
  Read both before changing UI or product behavior; keep tokens/theme overrides
  aligned with them.
