# Telegram summary

A one-way publish of the monthly summary to a private Telegram chat. Nothing
stays online: your machine sends a message, Telegram stores it, and you read it
days later with the laptop closed.

It publishes at two moments:

1. **After an import is saved** — you upload the screenshots, the summary
   follows automatically. Repeated saves of unchanged numbers are skipped.
2. **Once a day at a set time** (21:00 by default) — a heartbeat that also
   refreshes the "Atualizado há N dias" line.

```sh
finance publish --dry-run    # renders data/preview.png and prints the caption
finance publish              # send the card (identical summary is skipped)
finance publish --force      # send even if nothing changed
finance publish --text       # send the plain text summary instead
finance publish --month 2026-11
```

`--dry-run` writes `data/preview.png`, so you can open the card before it goes
out. If rendering or the photo upload fails, the text message is sent instead —
the summary is never lost.

## Daily send

```sh
finance schedule start          # every day at 21:00
finance schedule start 08:30    # or another 24-hour time
finance schedule status         # is it loaded? what time? last log lines
finance schedule run            # send now, exactly as the scheduled job would
finance schedule stop           # remove it
```

It uses a macOS LaunchAgent, so it survives reboots. If the Mac is asleep at the
set time, macOS runs the job when it wakes. It always sends, because its job is
to report how stale the numbers are.

## Sending screenshots to the bot

With the ingest bot running, the Telegram chat becomes the upload box:

1. Send one screenshot, several, or an album.
2. The bot downloads the largest version and runs the same OCR/import pipeline
   as the app's upload page.
3. It replies with the parsed rows and two buttons: **Salvar** / **Descartar**.
4. Nothing is written until you press Salvar; duplicates are blocked and
   reported. After saving, the card is republished automatically.

Notes:

- For the sharpest OCR, send the screenshot as a **file** (paperclip → File),
  not as a photo; Telegram compresses photos.
- Albums become one batch with one pair of buttons.
- Each row is marked `+` (new), `=` (already in the system) or `~` (OCR-variant
  of an existing purchase). Both `=` and `~` are skipped on save; if a `~` is
  genuinely a different purchase, add it in the app.
- When nothing is new, the **Salvar** button is hidden and only Descartar shows.
- Editing a row still happens in the app: the bot only confirms the batch.
- The Mac must be awake; queued images are processed when it reconnects.

```sh
finance bot start      # install the LaunchAgent and start polling
finance bot status     # loaded? pid? last log lines
finance bot stop       # stop and remove the LaunchAgent
finance bot run        # foreground, for debugging
```

Starting the bot removes any Telegram webhook (the always-on Worker) because
only one receiver can exist. To switch back: `finance bot stop` then
`finance webhook set`.

## Answering commands (always-on)

By default the bot is send-only. To ask it for numbers and get an answer with the
Mac closed, deploy the small Worker in [`cloudflare/`](../cloudflare/README.md):

| Command | Answer |
|---|---|
| `/resumo` | month total, committed %, banks, still to pay |
| `/grafico` | the card image |
| `/parcelas` | next six months with the balance after each |
| `/fatura` | every active bank |
| `/fatura itau` | one bank |

The Mac uploads a snapshot on every publish (`WORKER_URL` + `WORKER_TOKEN` in
`.env`), and the Worker answers from Cloudflare KV. No database, screenshots or
merchant names leave the machine.

```sh
finance webhook set      # point Telegram at the Worker
finance webhook status
finance webhook delete   # back to send-only
```


## Setup once

The usual failure is pressing **Start inside BotFather's chat**. That messages
BotFather, not your bot, so your bot receives nothing and `getUpdates` stays
empty (`{"ok":true,"result":[]}`).

### 1. Create the bot

1. In Telegram, open **@BotFather**.
2. Send `/newbot`, pick a name, then a username ending in `bot`
   (for example `lucas_finance_bot`).
3. BotFather replies with a **token** (`123456789:AA...`) and your bot's
   **username**. Keep both.

### 2. Open your bot — not BotFather

1. Go to `https://t.me/<your bot username>`.
2. Check the header shows **your bot's name**, not "BotFather".
3. Press **Start**, then send any text, for example `oi`.

If you don't see a Start button, the chat is already started; just send `oi`.

### 3. Get your chat id

```sh
finance telegram-id
```

It prints the bot it found, any webhook blocking updates, and the chat id. If it
says there are no messages, repeat step 2 — the message did not reach this bot.

### 4. Save the values

Create `.env` in the repo root (gitignored):

```
TELEGRAM_BOT_TOKEN=123456789:AA...
TELEGRAM_CHAT_ID=987654321
```

Then `finance restart`.

### 5. Send a test

```sh
finance publish --dry-run   # prints exactly what will be sent
finance publish             # sends it
```

## What gets sent

A **Windows 98 style card** (1080×1500 PNG) with a short caption:

- Income, month total and a segmented progress bar showing the share of income
  the month commits (`59% comprometido`). The income **value** is never drawn.
- Composition: card purchases, installments, subscriptions, fixed bills — biggest
  first
- **Every bank with activity**, biggest bill first: card purchases + installments
  as the bill, plus subscriptions for banks that have no imported transactions
  (Mercado Pago, PicPay, C6…). Each row shows its operation count.
- Installments for the next six months
- Reserva, when set in Overview
- Status bar with freshness and the render time

The month appears in the title bar. Income is **never printed**: it is only used
to compute `59% comprometido`, because the amount is private. If income is unset,
the card says so and skips the percentage. All five styles follow that rule.

## Card styles

Five looks over the same numbers:

| Style | Mood |
|---|---|
| `win98` | gray window, bevels, segmented bars (default) |
| `terminal` | green phosphor monospace, ASCII bars |
| `editorial` | off-white Swiss layout, serif month, thin rules |
| `dashboard` | dark cards, donut for the committed share |
| `receipt` | cream thermal receipt with dot leaders and a barcode |

See them side by side:

```sh
tools/preview_styles.py        # writes data/previews/ + contact-sheet.png
```

Switch the default in `.env`:

```
FINANCE_CARD_STYLE=dashboard
```

Or per send: `finance publish --style receipt --dry-run`.

`finance publish --text` sends the older text-only message instead.

The totals come from `app/reporting.month_view`, the same code the Summary page
renders. Per-card bills are display only and are never added to the monthly
total twice.

## Privacy and safety

- The token works like a password. It lives only in `.env`, which is gitignored,
  and never appears in logs or error messages.
- Amounts are stored in your private Telegram chat, on Telegram's servers.
- Only `sendMessage` is called: no webhook, no inbound port, no bot polling.
- Without a token and chat id, publishing is a silent no-op, so a fresh checkout
  and the test suite never try to reach the network.

## Turning the automatic publish off

Set `TELEGRAM_PUBLISH_AFTER_IMPORT=0` in `.env`. Manual `finance publish` still
works.

## Troubleshooting

| Message | Fix |
|---|---|
| `{"ok":true,"result":[]}` from getUpdates | Start the chat on `https://t.me/<bot>`, not in BotFather; send `oi`, then run `finance telegram-id` |
| `Telegram could not find that chat` | Press Start in the bot chat; recheck `TELEGRAM_CHAT_ID` |
| `Telegram rejected the bot token` | Recheck `TELEGRAM_BOT_TOKEN`; regenerate with BotFather if leaked |
| `could not reach Telegram` | No connection; the import still saved, retry later |
| `TLS certificate problem` | Already fixed by the bundled `certifi`. If it persists (company proxy), set `TELEGRAM_CA_BUNDLE=/path/to/ca.pem` |
| `the summary is N characters` | Should not happen; report it |
| No photo, text arrived instead | Image rendering or upload failed; the caption still carries the totals. `finance publish --dry-run` shows the error |
| Bot is silent or Telegram calls hang | IPv6 is advertised but broken; the app already prefers IPv4. Set `FINANCE_PREFER_IPV4=0` to compare |
