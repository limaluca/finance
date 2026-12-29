# Mobile app and always-on Telegram answers (Cloudflare Worker)

The Worker serves the read-only mobile PWA at `/` and answers Telegram
`/resumo`, `/grafico`, `/parcelas` and `/fatura` from the last snapshot your Mac
uploaded, so the laptop can be asleep.

The Telegram snapshot stores **numbers only**: totals, bank bills, the six-month
list, and Telegram's `file_id` for the card. The separate mobile snapshot is a
self-contained read-only HTML page (summary, recent spending, installments,
subscriptions, fixed bills and active Férias) protected by a password and a
signed HttpOnly session cookie. The Mac's SQLite database and screenshots never
leave the machine, and the mobile page never exposes income or savings.

## Option A — Cloudflare dashboard (no Node needed)

1. **Create the KV namespace.** Dashboard → **Storage & Databases → KV** →
   *Create namespace* → name it `finance-snapshot`.
2. **Create the Worker.** **Workers & Pages → Create → Worker**, name it
   `finance-bot`, deploy the default, then **Edit code**.
3. Paste the whole of [`worker.js`](worker.js), replacing the template.
4. **Bind the KV.** Worker → **Settings → Bindings → Add → KV namespace**:
   - Variable name: `SNAPSHOT`
   - Namespace: `finance-snapshot`
5. **Add secrets** (Settings → Variables and Secrets, type *Secret*):

   | Name | Value |
   |---|---|
   | `PUBLISH_TOKEN` | a long random string, e.g. `openssl rand -hex 32` |
   | `MOBILE_PASSWORD` | strong password/passphrase for the phone app |
   | `SESSION_SECRET` | another long random string for signing sessions |
   | `TELEGRAM_BOT_TOKEN` | the BotFather token |
   | `TELEGRAM_WEBHOOK_SECRET` | another long random string |
   | `TELEGRAM_CHAT_ID` | `272729404` |

6. **Deploy**, then copy the URL, e.g.
   `https://finance-bot.your-name.workers.dev`.
7. Visit `https://finance-bot.your-name.workers.dev/health` — it should say
   `{"ok":true}`.

## Option B — wrangler (Node 18+)

```sh
cd cloudflare
npx wrangler login
npx wrangler kv namespace create SNAPSHOT      # copy the id into wrangler.toml
npx wrangler secret put PUBLISH_TOKEN
npx wrangler secret put MOBILE_PASSWORD
npx wrangler secret put SESSION_SECRET
npx wrangler secret put TELEGRAM_BOT_TOKEN
npx wrangler secret put TELEGRAM_WEBHOOK_SECRET
npx wrangler secret put TELEGRAM_CHAT_ID
npx wrangler deploy
```

## Connect the Mac

Add to `.env`:

```
WORKER_URL=https://finance-bot.your-name.workers.dev
WORKER_TOKEN=<the same value as PUBLISH_TOKEN>
TELEGRAM_WEBHOOK_SECRET=<the same value as TELEGRAM_WEBHOOK_SECRET>
```

Then register the webhook and publish once:

```sh
finance restart
finance webhook set        # points Telegram at the Worker
finance publish --force    # sends the card and uploads both snapshots
```

Check it:

```sh
finance webhook status
finance mobile status
```

Then type `/resumo` in the bot chat. It should answer within a second — with the
Mac awake or asleep.

## Mobile app on your phone

Open `https://finance-bot.your-name.workers.dev` on the phone, enter
`MOBILE_PASSWORD`, and add it to the home screen. The phone keeps a cached copy
for offline viewing; logout clears the cached page and cookie.

Refresh the phone copy from the Mac whenever you want:

```sh
finance mobile publish     # upload a fresh snapshot now
finance mobile preview     # write data/mobile-preview.html for local inspection
finance mobile status      # check WORKER_URL / WORKER_TOKEN configuration
```

`finance publish` and saved imports also refresh the mobile snapshot. The mobile
app is intentionally read-only: use the desktop app to edit, import screenshots,
or mark fixed expenses as paid. The page shows the 300 most recent transactions
and never includes income or savings values.

## Commands

| Command | Answer |
|---|---|
| `/resumo` | month total, committed %, banks, still to pay |
| `/grafico` | the card image |
| `/parcelas` | next six months with the balance after each |
| `/fatura` | all banks |
| `/fatura itau` | one bank |

## Safety notes

- `/publish` requires the bearer token; bodies over 64 KB are rejected.
- `/publish/mobile` requires the same bearer token; bodies over ~900 KB are rejected.
- `/` and the mobile snapshot require a valid signed session cookie; `/login` is
  the only public app page. Cookies are `HttpOnly`, `Secure`, `SameSite=Lax` and
  expire after 30 days. `SESSION_SECRET` signs them.
- `/tg` requires Telegram's `X-Telegram-Bot-Api-Secret-Token` header.
- Any chat other than `TELEGRAM_CHAT_ID` gets silence.
- To stop the always-on answers, run `finance webhook delete`; publishing to the
  chat keeps working.
- KV and the Worker are on Cloudflare's free tier (100k requests/day), far above
  this use.

## Troubleshooting

| Symptom | Fix |
|---|---|
| `finance webhook set` says 403 | `WORKER_URL` wrong, or the Worker is not deployed |
| `/resumo` says "sem dados" | `finance publish --force` with `WORKER_URL` + `WORKER_TOKEN` in `.env`, then `finance restart` |
| `/grafico` cannot find the photo | The card message was deleted; run `finance publish --force` |
| Nothing answers | `finance webhook status`; check the Worker logs in the dashboard |
| Telegram calls take 10s+ or hang | IPv6 is advertised but broken. The app already prefers IPv4; to debug, set `FINANCE_PREFER_IPV4=0` |
| `worker rejected the snapshot (401)` | `WORKER_TOKEN` differs from `PUBLISH_TOKEN` |
