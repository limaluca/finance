#!/usr/bin/env python3
"""Point Telegram at the always-on Worker, or inspect the current webhook.

    tools/set_webhook.py status
    tools/set_webhook.py set
    tools/set_webhook.py delete

`set` needs WORKER_URL and TELEGRAM_WEBHOOK_SECRET in the environment or .env.
"""

import argparse
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import config, net  # noqa: E402

API = "https://api.telegram.org/bot{token}/{method}"


def call(token: str, method: str, payload: dict | None = None) -> dict:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    request = urllib.request.Request(
        API.format(token=token, method=method), data=data,
        headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=15,
                                    context=net.ssl_context()) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")
        raise SystemExit(f"Telegram rejected the request (HTTP {exc.code}): {body[:200]}")
    except urllib.error.URLError as exc:
        raise SystemExit(f"could not reach Telegram: {exc.reason}")


def status(token: str) -> int:
    info = call(token, "getWebhookInfo").get("result", {})
    if not info.get("url"):
        print("Webhook: none set (publishing to the chat still works).")
        return 0
    print(f"Webhook:  {info.get('url')}")
    print(f"Pending:  {info.get('pending_update_count', 0)} update(s)")
    if info.get("last_error_message"):
        print(f"Last error: {info['last_error_message']}")
    return 0


def set_webhook(token: str) -> int:
    if not config.WORKER_URL:
        raise SystemExit("WORKER_URL is not set. Add it to .env first.")
    if not config.TELEGRAM_WEBHOOK_SECRET:
        raise SystemExit("TELEGRAM_WEBHOOK_SECRET is not set. Add it to .env.")
    url = f"{config.WORKER_URL}/tg"
    result = call(token, "setWebhook", {
        "url": url,
        "secret_token": config.TELEGRAM_WEBHOOK_SECRET,
        "allowed_updates": ["message"],
        "drop_pending_updates": False,
    })
    if not result.get("ok"):
        raise SystemExit(f"Telegram said: {result.get('description', 'unknown error')}")
    print(f"Webhook set to {url}")
    print("Now run: finance publish --force")
    return 0


def delete_webhook(token: str) -> int:
    result = call(token, "deleteWebhook", {"drop_pending_updates": False})
    if not result.get("ok"):
        raise SystemExit(f"Telegram said: {result.get('description', 'unknown error')}")
    print("Webhook removed. The bot no longer answers; publishing still works.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Manage the Telegram webhook.")
    parser.add_argument("action", nargs="?", default="status",
                        choices=("status", "set", "delete"))
    args = parser.parse_args()
    if not config.TELEGRAM_BOT_TOKEN:
        raise SystemExit("TELEGRAM_BOT_TOKEN is not set. Add it to .env first.")
    if args.action == "set":
        return set_webhook(config.TELEGRAM_BOT_TOKEN)
    if args.action == "delete":
        return delete_webhook(config.TELEGRAM_BOT_TOKEN)
    return status(config.TELEGRAM_BOT_TOKEN)


if __name__ == "__main__":
    raise SystemExit(main())
