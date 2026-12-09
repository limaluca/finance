# Backlog — known caveats to address later

Captured from the app review on 2026-12-09. Ordered by importance.

## Critical

- **`app/main.py` is too large.** It is ~1,900 lines and mixes routing,
  orchestration, formatting helpers, and feature logic. Split it by domain
  (spending, summary/overview, imports/confirm, commitments, settings, csv,
  admin) into route modules or blueprints, keeping `app/main.py` as the app
  assembly point. Do this before adding more features.

## High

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

## Planned

- **Telegram always-on answers (phase 3).** The bot only publishes today; it
  never replies. To answer `/resumo`, `/grafico` and `/fatura` with the Mac
  closed, the snapshot has to live off the machine and something must receive
  Telegram's webhook:
  - `finance publish --upload` stores `summary.json` and `resumo.png` in
    Cloudflare KV through an authenticated `POST /publish`.
  - A Worker exposes `POST /tg/<secret>` as the Telegram webhook and answers the
    commands from KV; `/grafico` re-sends the stored PNG.
  - Config: `WORKER_URL`, `WORKER_TOKEN`, `TELEGRAM_WEBHOOK_SECRET`, kept in
    `.env` and never committed.
  - Reject any chat id other than `TELEGRAM_CHAT_ID`, so the endpoint cannot leak
    figures to a stranger who finds the URL.
  - Cloudflare's free tier (100k requests/day) is far above this use.
  - Degradation is graceful: if the Worker is down, the last published message
    is still readable in the chat.
  - Acceptance: with the Mac asleep, `/grafico` returns the last card and
    `/resumo` the last text, both within two seconds.

## Low

- (none right now)
