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
import uuid

from . import cloud, config, db, net

API_URL = "https://api.telegram.org/bot{token}/{method}"
LAST_HASH_KEY = "telegram_last_hash"
LAST_SENT_KEY = "telegram_last_sent_at"
LAST_FILE_ID_KEY = "telegram_last_file_id"
MAX_TEXT = 4096          # Telegram's limit for a single message
MAX_CAPTION = 1024       # photo captions are shorter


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
    return _response_json(request, timeout)


def _response_json(request: urllib.request.Request, timeout: float) -> dict:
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


def _multipart(fields: dict[str, str], file_field: str, filename: str,
               content: bytes, mime: str) -> tuple[bytes, str]:
    boundary = f"----finance{uuid.uuid4().hex}"
    chunks: list[bytes] = []
    for name, value in fields.items():
        chunks.append(f"--{boundary}\r\n".encode())
        chunks.append(
            f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode())
        chunks.append(str(value).encode("utf-8") + b"\r\n")
    chunks.append(f"--{boundary}\r\n".encode())
    chunks.append(f'Content-Disposition: form-data; name="{file_field}"; '
                  f'filename="{filename}"\r\n'.encode())
    chunks.append(f"Content-Type: {mime}\r\n\r\n".encode())
    chunks.append(content + b"\r\n")
    chunks.append(f"--{boundary}--\r\n".encode())
    return b"".join(chunks), boundary


def send_photo(png: bytes, caption: str = "", token: str | None = None,
               chat_id: str | None = None, silent: bool = True) -> dict:
    """Upload the summary card as a photo with a short caption."""
    token = token or config.TELEGRAM_BOT_TOKEN
    chat_id = chat_id or config.TELEGRAM_CHAT_ID
    if not token or not chat_id:
        raise TelegramError(
            "Telegram is not configured. Put TELEGRAM_BOT_TOKEN and "
            "TELEGRAM_CHAT_ID in .env, then restart the app.")
    if len(caption) > MAX_CAPTION:
        caption = caption[:MAX_CAPTION - 1] + "…"
    fields = {
        "chat_id": chat_id,
        "caption": caption,
        "parse_mode": "HTML",
        "disable_notification": "true" if silent else "false",
    }
    body, boundary = _multipart(fields, "photo", "resumo.png", png, "image/png")
    request = urllib.request.Request(
        API_URL.format(token=token, method="sendPhoto"),
        data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    return _response_json(request, timeout=30)


def _photo_file_id(result: dict) -> str:
    photos = (result or {}).get("photo") or []
    return photos[-1].get("file_id", "") if photos else ""


def _upload_snapshot(view: dict, file_id: str | None) -> None:
    """Keep the Worker's copy in step; never fail a publish over it."""
    if view is None or not cloud.configured():
        return
    try:
        cloud.upload(view, file_id)
    except Exception as exc:  # noqa: BLE001 - publishing already succeeded
        print(f"worker upload skipped ({exc})")


def publish(text: str | None = None, force: bool = False,
            month: str | None = None, image: bool = False,
            style: str | None = None, transport=None,
            photo_transport=None) -> dict:
    """Send the summary, skipping an identical one unless `force`.

    `transport` and `photo_transport` exist for tests: pass a function taking
    the text or the PNG bytes instead of talking to the network. If rendering or
    uploading the image fails, the plain text message is sent instead.
    """
    from . import chart, snapshot

    style = style or config.CARD_STYLE or chart.DEFAULT_STYLE
    view = None
    png: bytes | None = None
    if text is None:
        view = snapshot.build_view(month)
        if image:
            try:
                png = chart.render_summary_png(view, style=style)
                text = chart.caption_for(view)
            except Exception as exc:  # noqa: BLE001 - never lose the summary
                print(f"summary image failed, sending text instead ({exc})")
                image = False
        if not image:
            text = snapshot.render_text(view)

    # Compare the data, not the rendered text: the message carries a time stamp,
    # so hashing the text would make every send look like a change.
    payload = {"mode": "image" if image else "text", "style": style}
    if view is not None:
        payload["view"] = view
        digest = hashlib.sha256(
            json.dumps(payload, sort_keys=True, default=str)
            .encode("utf-8")).hexdigest()
    else:
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    if not force and db.get_setting(LAST_HASH_KEY) == digest:
        _upload_snapshot(view, db.get_setting(LAST_FILE_ID_KEY))
        return {"sent": False, "reason": "unchanged", "chars": len(text),
                "mode": payload["mode"], "style": style}

    file_id = ""
    if image and png is not None:
        if photo_transport is not None:
            photo_transport(png, text)
        else:
            result = send_photo(png, text)
            file_id = _photo_file_id(result)
            if file_id:
                db.set_setting(LAST_FILE_ID_KEY, file_id)
    elif transport is not None:
        transport(text)
    else:
        send_message(text)

    _upload_snapshot(view, file_id or db.get_setting(LAST_FILE_ID_KEY))
    db.set_setting(LAST_HASH_KEY, digest)
    db.set_setting(LAST_SENT_KEY, db.now_iso())
    return {"sent": True, "chars": len(text), "mode": payload["mode"],
            "style": style}
