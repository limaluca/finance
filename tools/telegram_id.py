#!/usr/bin/env python3
"""Work out what is missing in the Telegram setup, and print your chat id.

    tools/telegram_id.py                 diagnose and print the id
    tools/telegram_id.py --token TOKEN   use a token instead of .env
    tools/telegram_id.py --delete-webhook
                                          clear a webhook that blocks getUpdates

Only calls getMe, getWebhookInfo, getUpdates and (optionally) deleteWebhook.
It never sends a message and never prints the token.
"""

import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import config, net  # noqa: E402

API = "https://api.telegram.org/bot{token}/{method}"


def call(token: str, method: str, **params) -> dict:
    url = API.format(token=token, method=method)
    if params:
        url += "?" + urllib.parse.urlencode(params)
    with urllib.request.urlopen(url, timeout=10,
                                context=net.ssl_context()) as response:
        return json.loads(response.read().decode("utf-8"))


def network_hint(exc: urllib.error.URLError) -> str:
    reason = str(exc.reason)
    if "CERTIFICATE" in reason.upper() or "SSL" in reason.upper():
        return ("TLS certificate problem. On macOS, run "
                "/Applications/Python 3.*/Install Certificates.command, "
                "then try again.")
    return f"Could not reach Telegram: {reason}"


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Check the Telegram bot setup and find your chat id.")
    parser.add_argument("--token", help="bot token (default: TELEGRAM_BOT_TOKEN)")
    parser.add_argument("--delete-webhook", action="store_true",
                        help="remove a webhook that stops getUpdates from working")
    args = parser.parse_args()

    token = (args.token or config.TELEGRAM_BOT_TOKEN or "").strip()
    if not token:
        print("No token found.")
        print("Put TELEGRAM_BOT_TOKEN=... in .env at the repo root, or pass --token.")
        return 2

    try:
        me = call(token, "getMe")
    except urllib.error.HTTPError as exc:
        print(f"Telegram rejected the token (HTTP {exc.code}).")
        print("Copy it again from @BotFather; it looks like 123456789:AA...")
        return 1
    except urllib.error.URLError as exc:
        print(network_hint(exc))
        return 1

    bot = me["result"]
    username = bot.get("username", "")
    print(f"Bot:  {bot.get('first_name')} (@{username})")
    print(f"Open: https://t.me/{username}")
    print()

    try:
        hook = call(token, "getWebhookInfo").get("result", {})
    except urllib.error.HTTPError:
        hook = {}
    if hook.get("url"):
        print(f"A webhook is set: {hook['url']}")
        if args.delete_webhook:
            call(token, "deleteWebhook", drop_pending_updates="false")
            print("Webhook removed. Try again.")
        else:
            print("That blocks getUpdates. Re-run with --delete-webhook")
            print("(only if you are NOT using the always-on Worker).")
            print()

    try:
        updates = call(token, "getUpdates", timeout=0, limit=100)
    except urllib.error.HTTPError as exc:
        if exc.code == 409:
            print("Telegram says a webhook or another process is reading updates.")
            print("Re-run with --delete-webhook, and close any other bot process.")
        else:
            print(f"Could not read updates (HTTP {exc.code}).")
        return 1

    chats: dict[int, dict] = {}
    for update in updates.get("result", []):
        message = (update.get("message") or update.get("edited_message")
                   or update.get("channel_post") or {})
        chat = message.get("chat") or {}
        if chat.get("id") is not None:
            chats[chat["id"]] = chat

    if not chats:
        print("No messages yet. Do this, in this order:")
        print(f"  1. Open https://t.me/{username}")
        print("     (make sure the header shows your bot, not BotFather)")
        print("  2. Press Start, then send it any text, like: oi")
        print("  3. Run this command again.")
        return 1

    print("Chats that messaged this bot:")
    for chat_id, chat in chats.items():
        name = chat.get("title") or " ".join(
            part for part in (chat.get("first_name"), chat.get("last_name")) if part)
        print(f"  id {chat_id}  {chat.get('type', '?')}  {name or '(no name)'}")
    print()
    chosen = list(chats)[0] if len(chats) == 1 else None
    if chosen is not None:
        print("Put this in .env, then run: finance restart")
        print(f"TELEGRAM_BOT_TOKEN={token[:6]}...   (keep the one you already have)")
        print(f"TELEGRAM_CHAT_ID={chosen}")
    else:
        print("More than one chat: pick the id above (your own, type 'private').")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
