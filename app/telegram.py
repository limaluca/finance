"""One-way publishing to Telegram.

There is no webhook and no polling: this only calls `sendMessage`, so nothing
has to stay online or expose a port. Telegram stores the message, which is what
makes it readable days later with the laptop closed.

The bot token is a password. It is read from the environment (or the gitignored
`.env`) and never written into code, logs or error messages.
"""

import hashlib
import json
import urllib.error
import urllib.request

from . import config, db, net

API_URL = "https://api.telegram.org/bot{token}/{method}"
LAST_HASH_KEY = "telegram_last_hash"
LAST_SENT_KEY = "telegram_last_sent_at"
MAX_TEXT = 4096          # Telegram's limit for a single message


class TelegramError(RuntimeError):
    """A configuration or delivery problem, worded for a human."""


def _human_error(detail: str) -> str:
    lowered = (detail or "").lower()
    if "certificate" in lowered or "ssl" in lowered:
        return ("TLS certificate problem reaching Telegram. On macOS run "
                "/Applications/Python 3.*/Install Certificates.command and retry.")
    if "chat not found" in lowered or "chat_id" in lowered:
        return ("Telegram could not find that chat. Press Start in the bot chat "
                "and check TELEGRAM_CHAT_ID.")
    if "unauthorized" in lowered or "not found" in lowered:
        return "Telegram rejected the bot token. Check TELEGRAM_BOT_TOKEN."
    if "blocked" in lowered:
        return "The bot is blocked. Unblock it in Telegram, then try again."
    return f"Telegram said: {detail}"


def _post(token: str, method: str, payload: dict, timeout: float = 10.0) -> dict:
    request = urllib.request.Request(
        API_URL.format(token=token, method=method),
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=timeout,
                                    context=net.ssl_context()) as response:
            body = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        try:
            detail = json.loads(exc.read().decode("utf-8")).get("description", "")
        except Exception:  # noqa: BLE001 - any unreadable body is still an error
            detail = exc.reason
        raise TelegramError(_human_error(str(detail))) from None
    except urllib.error.URLError as exc:
        raise TelegramError(_human_error(str(exc.reason))) from None
    if not body.get("ok"):
        raise TelegramError(_human_error(str(body.get("description", ""))))
    return body.get("result", {})


def send_message(text: str, token: str | None = None,
                 chat_id: str | None = None, silent: bool = True) -> dict:
    token = token or config.TELEGRAM_BOT_TOKEN
    chat_id = chat_id or config.TELEGRAM_CHAT_ID
    if not token or not chat_id:
        raise TelegramError(
            "Telegram is not configured. Put TELEGRAM_BOT_TOKEN and "
            "TELEGRAM_CHAT_ID in .env, then restart the app.")
    if len(text) > MAX_TEXT:
        raise TelegramError(
            f"the summary is {len(text)} characters, over Telegram's {MAX_TEXT} limit")
    return _post(token, "sendMessage", {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
        "disable_notification": silent,
    })


def publish(text: str | None = None, force: bool = False,
            month: str | None = None, transport=None) -> dict:
    """Send the summary, skipping an identical one unless `force`.

    `transport` exists for tests: pass a function taking the text instead of
    talking to the network.
    """
    view = None
    if text is None:
        from . import snapshot

        view = snapshot.build_view(month)
        text = snapshot.render_text(view)

    # Compare the data, not the rendered text: the message carries a time stamp,
    # so hashing the text would make every send look like a change.
    digest = (hashlib.sha256(json.dumps(view, sort_keys=True, default=str)
                             .encode("utf-8")).hexdigest()
              if view is not None
              else hashlib.sha256(text.encode("utf-8")).hexdigest())
    if not force and db.get_setting(LAST_HASH_KEY) == digest:
        return {"sent": False, "reason": "unchanged", "chars": len(text)}

    if transport is not None:
        transport(text)
    else:
        send_message(text)

    db.set_setting(LAST_HASH_KEY, digest)
    db.set_setting(LAST_SENT_KEY, db.now_iso())
    return {"sent": True, "chars": len(text)}
