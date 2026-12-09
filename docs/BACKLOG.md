# Backlog — known caveats to address later

Captured from the app review on 2026-12-09. Ordered by importance.

## Critical

- **`app/main.py` is too large.** It is ~1,900 lines and mixes routing,
  orchestration, formatting helpers, and feature logic. Split it by domain
  (spending, summary/overview, imports/confirm, commitments, settings, csv,
  admin) into route modules or blueprints, keeping `app/main.py` as the app
  assembly point. Do this before adding more features.

## High

- **Large uncommitted working tree.** ~1,600 lines across `app/` and templates
  are uncommitted, plus untracked `app/itau_parser.py`, `overview.html`,
  `settings.html`, `recurring_categories.html`, `docs/specs/financial-overview/`,
  and `tools/check_overview.py`. Commit or move to a branch so the work is
  recoverable.
- **Documentation drift.** `README.md` still describes older behavior
  (Inter-only, cutoff 21). Update it for Itaú, per-bank cutoffs, upload
  templates, Overview, and the new settings pages.

## Medium

- **Overview spec is still Draft.** `docs/specs/financial-overview/` says owner
  approval is required before implementation, but the feature is in the tree.
  Either approve the spec or mark it implemented.
- **macOS-leaning OCR.** The best path needs Apple Vision; Tesseract fallback is
  lower quality. Document the Linux/Windows limitation or improve the fallback.
- **No auth / localhost only.** Fine for personal desktop use. If it is ever
  hosted, add authentication and harden upload handling first.
- **Strict same-day dedupe.** Same merchant + same amount + same day is always an
  "exact" duplicate and is blocked. Consider a way to override for genuinely
  repeated identical purchases.

## Low

- (none right now)
