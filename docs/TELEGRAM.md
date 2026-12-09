# Telegram summary

A one-way publish of the monthly summary to a private Telegram chat. Nothing
stays online: your machine sends a message, Telegram stores it, and you read it
days later with the laptop closed.

```sh
finance publish --dry-run    # preview exactly what will be sent
finance publish              # send now (identical summary is skipped)
finance publish --force      # send even if nothing changed
finance publish --month 2026-11
```

It also runs automatically after an import is saved, unless disabled.

## Setup once

1. **Create the bot.** In Telegram, message **@BotFather**, send `/newbot`, pick a
   name and a username ending in `bot`. It replies with a token that looks like
   `123456789:AA...`.
2. **Start the chat.** Open your new bot and press **Start**. A bot cannot
   message you first.
3. **Find your chat id.** With the bot open, visit
   `https://api.telegram.org/bot<TOKEN>/getUpdates` in a browser and read
   `"chat":{"id":...}`. That number is your id.
4. **Store both** in the gitignored `.env` at the repo root:

   ```
   TELEGRAM_BOT_TOKEN=123456789:AA...
   TELEGRAM_CHAT_ID=987654321
   ```

5. Restart the app so it picks the values up, then run
   `finance publish --dry-run` and `finance publish`.

If `getUpdates` returns an empty list, send the bot any message and reload.

## What gets sent

- Open bill per card: purchases, installments, total, and the statement period
- Month commitments: installments, subscriptions, fixed bills, month total
- Next month's installments
- Top three categories
- Freshness: "Atualizado há 3 dias · 369 lançamentos"

The last line is deliberate: publishing is manual, so the message tells you when
the numbers were last refreshed.

Nothing is invented: the totals come from `app/reporting.month_view`, the same
code the Summary page renders.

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
| `Telegram could not find that chat` | Press Start in the bot chat; recheck `TELEGRAM_CHAT_ID` |
| `Telegram rejected the bot token` | Recheck `TELEGRAM_BOT_TOKEN`; regenerate with BotFather if leaked |
| `could not reach Telegram` | No connection; the import still saved, retry later |
| `the summary is N characters` | Should not happen; report it |
