# Financial Overview — Task Plan

Status: Draft — implementation blocked on owner approval of requirements/design  
Last updated: 2026-12-07

## Vertical implementation slices

### T-1 — Read-only data access and income/cash schema

- **Requirements:** FR-19–FR-23, FR-30, FR-40–FR-42.
- **Likely files:** `app/db.py`, `app/overview.py`, `app/main.py`, `app/templates/settings.html`, `tools/check_overview.py`.
- **Tests:** T-IN1–T-IN10; empty database; income effective-month boundaries; amount parsing; invalid/duplicate values; read-only connection and repeatable migration on temporary database.
- **Done when:** Income and cash can be edited in Settings; income lookup uses effective-month semantics; page reads never migrate/write; no personal database is used by feature checks.

### T-2 — Monthly snapshots

- **Requirements:** FR-36, FR-34.
- **Likely files:** `app/db.py`, `app/main.py`, `app/templates/settings.html`, portable export serializer, `tools/check_overview.py`.
- **Tests:** Snapshot migration twice; one snapshot per month; payload includes installment/subscription/fixed/income values; GET does not create a snapshot; duplicate capture does not overwrite.
- **Done when:** Explicit Settings action captures a timestamped snapshot; underlying financial rows are unchanged; snapshot data appears in portable export.

### T-3 — Overview computation for a selected month

- **Requirements:** FR-2–FR-18, FR-25, FR-29, FR-37.
- **Likely files:** `app/overview.py`, `app/db.py`, shared Summary calculation/helper if needed, `app/commitments.py` only if a pure reusable boundary is required, `tools/check_overview.py`.
- **Tests:** T-PG1–T-PG5, installment arithmetic for three synthetic plans, statement cutoff boundaries, Summary reconciliation for at least three months, overlap ledger, duplicate candidates, refund/transfer handling, empty/partial states.
- **Done when:** A plain report structure contains data and labels for all specified datasets; integer-cent reconciliation succeeds; all rule reuse/reimplementation differences are documented.

### T-4 — Live page, charts, accessibility, and mobile layout

- **Requirements:** FR-1, FR-12–FR-18, FR-24–FR-29, FR-38–FR-40.
- **Likely files:** `app/main.py`, `app/templates/base.html`, `app/templates/overview.html`, `app/templates/overview_print.html`, `app/static/style.css`.
- **Tests:** T-PG1–T-PG7; empty and populated pages; current/past/future month navigation; 360/390/430 px viewport check; chart data/table equivalence; no horizontal overflow; route timing measurement.
- **Done when:** Page follows the existing desktop theme and works on phone widths; each section states month type, period, confidence; every chart has matching text/table values.

### T-5 — JSON and CSV ZIP exports

- **Requirements:** FR-31–FR-35, FR-38, FR-41–FR-42.
- **Likely files:** `app/overview_exports.py`, `app/main.py`, `app/templates/overview.html`, `tools/check_overview.py`.
- **Tests:** T-EX1–T-EX4; JSON schema/version; standard CSV parser; UTF-8 Portuguese merchant; same numeric values as page; absent income reason; formula-safe text; no server-side file writes.
- **Done when:** JSON and CSV ZIP download directly from the app and match the same `OverviewReport` object.

### T-6 — Printable HTML and portable data bundle

- **Requirements:** FR-31–FR-35, FR-38, FR-41–FR-42.
- **Likely files:** `app/overview_exports.py`, print template/CSS, `app/db.py`, `tools/check_overview.py`.
- **Tests:** Export page values match; print hides menu/control elements and preserves chart labels/tables; portable ZIP has all agreed datasets and dictionary; no screenshot/OCR/credential files; no artifact persists on disk.
- **Done when:** Browser print produces a readable report; portable ZIP is schema-documented and contains expected data tables.

### T-7 — Real-data verification and project documentation

- **Requirements:** All approved requirements; NFR-1–NFR-7.
- **Likely files:** `tools/check_overview.py`, `docs/conventions.md`, README, glossary, decision log, finalized specs.
- **Tests/checks:** Full `bin/finance check`; full new Overview check; Summary comparisons for three months; three-plan hand checks; five near-cutoff rows; DB-copy before/after; reproducibility; privacy/content scan; response-time measurement.
- **Done when:** Requirements trace to passing checks; measured performance is recorded without personal values; docs reflect shipped behavior; owner reviews the live page and confirms overlap interpretation.

## Traceability

| Requirement IDs | Task(s) | Test/check |
|---|---|---|
| FR-1 | T-4 | Page integration/menu route |
| FR-2–FR-6 | T-3, T-4 | T-PG2, T-PG4; three-month Summary bridge |
| FR-7–FR-11 | T-3 | Overlap/duplicate/refund/transfer synthetic fixtures |
| FR-12–FR-14 | T-3, T-4 | Category/coverage fixtures; T-PG7 |
| FR-15 | T-3, T-4 | Three-plan schedule arithmetic and calendar sum |
| FR-16–FR-18 | T-3, T-4 | Fixed tick/subscription/overlap fixtures |
| FR-19–FR-23 | T-1, T-4 | T-IN1–T-IN10; next-request update checks |
| FR-24–FR-27 | T-3, T-4 | Calendar/scenario hand calculations with synthetic data |
| FR-28–FR-29 | T-3, T-4 | Fact/Estimate/Suggestion and not-assessed assertions |
| FR-30 | T-1, T-3, T-7 | T-PG5 and read-only connection proof |
| FR-31–FR-35 | T-5, T-6 | T-EX1–T-EX5 |
| FR-36 | T-2 | Snapshot idempotency and no financial-row mutation |
| FR-37–FR-40 | T-3, T-4 | Partial/empty/mobile/accessibility checks |
| FR-41–FR-42 | T-1, T-5, T-6 | No-network scan; auth middleware integration point |
| NFR-1–NFR-7 | T-1–T-7 | Read-only, privacy, performance, accessibility, determinism checklist |

## Order and gates

1. Owner approves requirements and technical design; unresolved thresholds are decided or explicitly recorded as assumptions.
2. Create a private database backup; run migration and feature checks on a temporary copy.
3. Complete T-1 and T-2, then T-3, before building UI.
4. Complete T-4, T-5, and T-6, verifying each export against the same report object.
5. Complete T-7 using a copy of the live database, not the live DB for test writes.
6. Owner reviews the rendered page and overlap list before close-out.

