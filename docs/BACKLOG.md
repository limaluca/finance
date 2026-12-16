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

## Built, awaiting deployment

- **Telegram always-on answers.** Code and guide live in `cloudflare/`
  (`worker.js`, `wrangler.toml`, `README.md`). The Mac uploads a numbers-only
  snapshot to KV on every publish; the Worker answers `/resumo`, `/grafico`,
  `/parcelas` and `/fatura` with the laptop closed. Deployment needs a
  Cloudflare account and `finance webhook set`. Until then the bot is send-only
  and those commands are silent.
  - Guard: `/publish` needs the bearer token; `/tg` needs Telegram's secret
    header; only `TELEGRAM_CHAT_ID` receives answers.
  - Acceptance: with the Mac asleep, `/grafico` returns the last card and
    `/resumo` the last totals, both within two seconds.

## Planned

- **Send an image to the bot, the app processes it (plan, not built).** The bot
  already reads screenshots and leaves them pending for approval. The gaps to
  close, in order:
  1. **Card from the caption.** A photo sent with the caption `C6` (or any card
     name) sets the card, so the approval page needs no extra step.
  2. **Approval notice back in Telegram.** When a batch is saved in the app, the
     bot posts "Aprovado: N lançamentos · C6" to the chat.
  3. **Live pending count.** A badge in the app's navigation shows the number of
     batches waiting for approval, refreshed while the page is open.
  4. **Optional auto-approve, off by default.** Per card, rows that are new and
     read cleanly are saved without review. Needs your decision after a few weeks
     of reviewing the bot's readings.
  5. **Always-on intake (later).** OCR needs the Mac, so images sent while it is
     asleep wait in Telegram and are read on wake. A Worker can queue them, but
     cannot read them itself.
  Acceptance for 1–3: photo with caption `C6` → pending batch on C6 → approval
  message in the chat within a few seconds of saving.

## Low

- (none right now)
