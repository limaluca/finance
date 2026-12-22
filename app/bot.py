"""Telegram ingest bot: screenshots in, parsed batch out, confirm with buttons.

The Mac polls Telegram (`getUpdates`, outbound only), downloads each photo,
runs the same pipeline as the web upload, and asks before saving. Nothing is
written until the inline **Salvar** button is pressed.

The bot needs the Mac awake. That is deliberate for this first version: no
hosting, no public endpoint, and the same parser behaviour as the app.
"""

import html
import json
import time
import urllib.error
import urllib.request
from datetime import date, datetime
from pathlib import Path

from . import chart, config, db, ingest, net

OFFSET_KEY = "telegram_bot_offset"
GROUP_WINDOW = 1.5          # seconds to wait for the rest of an album
MAX_ITEMS = 10
ALLOWED_DOCUMENT_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".heic", ".heif"}


class BotError(RuntimeError):
    """A Telegram or configuration problem, worded for a human."""


class Client:
    """The handful of Telegram calls the bot needs."""

    def __init__(self, token: str | None = None, chat_id: str | None = None):
        self.token = token or config.TELEGRAM_BOT_TOKEN
        self.chat_id = str(chat_id or config.TELEGRAM_CHAT_ID or "")
        if not self.token or not self.chat_id:
            raise BotError(
                "Telegram is not configured. Put TELEGRAM_BOT_TOKEN and "
                "TELEGRAM_CHAT_ID in .env, then restart the bot.")

    def call(self, method: str, payload: dict | None = None,
             timeout: float = 60.0) -> dict:
        request = urllib.request.Request(
            f"https://api.telegram.org/bot{self.token}/{method}",
            data=json.dumps(payload or {}).encode("utf-8"),
            headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=timeout,
                                        context=net.ssl_context()) as response:
                body = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")
            if exc.code == 409:
                raise BotError(
                    "Telegram says a webhook is receiving updates. Run "
                    "`finance webhook delete`, then start the bot again.") from None
            raise BotError(f"Telegram HTTP {exc.code}: {detail[:200]}") from None
        except urllib.error.URLError as exc:
            raise BotError(f"could not reach Telegram: {exc.reason}") from None
        except (TimeoutError, OSError) as exc:
            raise BotError(f"Telegram timed out: {exc}") from None
        if not body.get("ok"):
            raise BotError(f"Telegram said: {body.get('description', 'unknown error')}")
        return body.get("result", {})

    def get_updates(self, offset: int, timeout: int = 50) -> list[dict]:
        return self.call("getUpdates", {
            "offset": offset,
            "timeout": timeout,
            "allowed_updates": ["message", "callback_query"],
        }, timeout=timeout + 30) or []

    def download(self, file_id: str) -> tuple[bytes, str]:
        info = self.call("getFile", {"file_id": file_id})
        file_path = info.get("file_path") or ""
        suffix = Path(file_path).suffix.lower() or ".jpg"
        url = f"https://api.telegram.org/file/bot{self.token}/{file_path}"
        try:
            with urllib.request.urlopen(url, timeout=60,
                                        context=net.ssl_context()) as response:
                return response.read(), suffix
        except urllib.error.URLError as exc:
            raise BotError(f"could not download the image: {exc.reason}") from None
        except (TimeoutError, OSError) as exc:
            raise BotError(f"image download timed out: {exc}") from None

    def send(self, text: str, keyboard: dict | None = None) -> dict:
        payload = {
            "chat_id": self.chat_id,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }
        if keyboard:
            payload["reply_markup"] = keyboard
        return self.call("sendMessage", payload)

    def answer_callback(self, callback_id: str, text: str) -> None:
        try:
            self.call("answerCallbackQuery", {"callback_query_id": callback_id,
                                              "text": text})
        except BotError:
            pass

    def remove_buttons(self, message: dict) -> None:
        try:
            self.call("editMessageReplyMarkup", {
                "chat_id": message.get("chat", {}).get("id"),
                "message_id": message.get("message_id"),
                "reply_markup": {"inline_keyboard": []},
            })
        except BotError:
            pass


def _escape(text: str) -> str:
    return html.escape(text or "", quote=False)


def _short_day(iso: str) -> str:
    try:
        return datetime.fromisoformat(iso).strftime("%d/%m")
    except (TypeError, ValueError):
        return (iso or "")[:10]


def _bill_text(bill: dict | None) -> str:
    if not bill:
        return ""
    return (f"Fatura {bill.get('bank') or 'cartão'} · {_month_label(bill.get('month'))}: "
            f"<b>{chart.money(bill['total_cents'])}</b>")


MONTHS_SHORT = ("jan", "fev", "mar", "abr", "mai", "jun",
                "jul", "ago", "set", "out", "nov", "dez")


def _month_label(month: str | None) -> str:
    try:
        year, number = str(month).split("-")
        return f"{MONTHS_SHORT[int(number) - 1]}/{year}"
    except (ValueError, IndexError):
        return str(month or "")


def duplicate_counts(rows: list[dict]) -> dict:
    exact = sum(1 for row in rows if row.get("duplicate_kind") == "exact")
    likely = sum(1 for row in rows if row.get("duplicate_kind") == "likely")
    return {"total": len(rows), "exact": exact, "likely": likely,
            "new": len(rows) - exact - likely}


def format_batch(batch_id: str, image_count: int, card: str | None = None,
                 module=ingest) -> tuple[str, dict]:
    rows = module.batch_rows(batch_id)
    bill = module.batch_bill(batch_id)
    counts = duplicate_counts(rows)

    heading = (f"<b>Recebi {image_count} imagem(ns)</b> — "
               f"{counts['total']} lançamento(s)")
    lines = []
    for row in rows[:15]:
        kind = row.get("duplicate_kind")
        marker = "=" if kind == "exact" else ("~" if kind == "likely" else "+")
        lines.append(
            f"{marker} {_short_day(row.get('occurred_on', ''))}  "
            f"{(row.get('merchant') or '')[:26]:<26}  "
            f"{chart.money(int(row.get('amount_cents') or 0))}")
    if len(rows) > 15:
        lines.append(f"… e mais {len(rows) - 15}")

    summary = (f"{counts['new']} novo(s) · {counts['exact']} já existe(m) · "
               f"{counts['likely']} parecido(s)")

    parts = [heading]
    if lines:
        parts.append("<pre>" + _escape("\n".join(lines)) + "</pre>")
        if counts["exact"] or counts["likely"]:
            parts.append("<i>+ novo   = já existe   ~ parecido</i>")
    else:
        parts.append("Nenhuma compra reconhecida. O texto do OCR está no app.")
    parts.append(summary)
    if counts["new"] == 0:
        parts.append("<b>Nada novo para aprovar.</b>")
    if bill:
        parts.append(_bill_text(bill))
    if card:
        parts.append(f"Cartão detectado: <b>{html.escape(card)}</b>.")
        parts.append("Aguardando sua revisão no app → <b>Import history</b>.")
    else:
        parts.append("Aguardando sua revisão no app → <b>Import history</b>. "
                     "Escolha o cartão ao revisar.")
    return "\n".join(parts), counts


def help_text() -> str:
    return (
        "<b>Envie suas capturas de tela aqui.</b>\n\n"
        "Eu leio com o mesmo OCR do app, deixo o lote <b>pendente</b> e você "
        "aprova no app → <b>Import history</b>.\n\n"
        "• Uma imagem ou um álbum por vez\n"
        "• Para melhor leitura, envie como <b>arquivo</b>, não como foto\n"
        "• Nada é salvo automaticamente\n\n"
        "Depois de aprovar no app, o resumo do Telegram é atualizado."
    )


class IngestBot:
    def __init__(self, client: Client, ingest_module=ingest,
                 clock=time.monotonic, log=print):
        self.client = client
        self.ingest = ingest_module
        self.clock = clock
        self.log = log
        self.groups: dict[str, dict] = {}
        self.running = True

    # --- lifecycle ----------------------------------------------------

    def stop(self) -> None:
        self.running = False

    def take_over_webhook(self) -> None:
        info = self.client.call("getWebhookInfo")
        if info.get("url"):
            self.client.call("deleteWebhook", {"drop_pending_updates": False})
            self.log("webhook removed (was pointing at the Worker); polling now")

    def run(self, once: bool = False) -> int:
        offset = int(db.get_setting(OFFSET_KEY) or 0)
        while self.running:
            timeout = 0 if once else (1 if self.groups else 50)
            try:
                updates = self.client.get_updates(offset, timeout=timeout)
            except BotError as exc:
                self.log(f"poll failed: {exc}")
                if once:
                    return 1
                time.sleep(5)
                continue
            for update in updates:
                try:
                    self.handle(update)
                except Exception as exc:  # noqa: BLE001 - keep the bot alive
                    self.log(f"update {update.get('update_id')} failed: {exc}")
                offset = int(update.get("update_id", offset)) + 1
                db.set_setting(OFFSET_KEY, str(offset))
            self.flush_groups(force=once)
            if once:
                return 0
        return 0

    # --- updates ------------------------------------------------------

    def handle(self, update: dict) -> None:
        if "callback_query" in update:
            self.handle_callback(update["callback_query"])
            return
        message = update.get("message")
        if not message:
            return
        chat_id = str(message.get("chat", {}).get("id", ""))
        if chat_id != self.client.chat_id:
            return

        if message.get("text"):
            command = message["text"].strip().split()[0].lower()
            if command in ("/start", "/ajuda", "/help"):
                self.client.send(help_text())
            else:
                self.client.send("Envie uma captura de tela para eu processar.\n\n"
                                 + help_text())
            return

        file_id, name = self._image_from(message)
        if not file_id:
            return

        group_id = message.get("media_group_id")
        reference = datetime.fromtimestamp(message.get("date", time.time())).date()
        if not group_id:
            self._process([(file_id, name)], reference)
            return

        group = self.groups.setdefault(group_id, {
            "items": [], "reference": reference, "deadline": 0.0,
        })
        group["items"].append((file_id, name))
        group["deadline"] = self.clock() + GROUP_WINDOW

    def _image_from(self, message: dict) -> tuple[str, str]:
        if message.get("photo"):
            largest = max(message["photo"], key=lambda p: p.get("width", 0)
                          * p.get("height", 0))
            stamp = datetime.fromtimestamp(
                message.get("date", time.time())).strftime("%Y-%m-%d_%H-%M-%S")
            return largest.get("file_id", ""), f"foto_{stamp}.jpg"
        document = message.get("document") or {}
        name = document.get("file_name") or "arquivo"
        suffix = Path(name).suffix.lower()
        mime = (document.get("mime_type") or "").lower()
        if suffix in ALLOWED_DOCUMENT_SUFFIXES or mime.startswith("image/"):
            return document.get("file_id", ""), name
        return "", name

    def flush_groups(self, force: bool = False) -> None:
        now = self.clock()
        for key in list(self.groups):
            group = self.groups[key]
            if force or now >= group["deadline"]:
                del self.groups[key]
                self._process(group["items"], group["reference"])

    def _process(self, entries: list[tuple[str, str]], reference: date) -> None:
        entries = entries[:MAX_ITEMS]
        self.client.send(f"Processando {len(entries)} imagem(ns)…")
        items = []
        failures = []
        used_names: dict[str, int] = {}
        for file_id, name in entries:
            try:
                payload, suffix = self.client.download(file_id)
            except BotError as exc:
                failures.append(f"{name}: {exc}")
                continue
            if len(payload) > config.MAX_UPLOAD_BYTES:
                failures.append(f"{name}: larger than the upload limit")
                continue
            if not Path(name).suffix:
                name = f"{name}{suffix}"
            if name in used_names:
                used_names[name] += 1
                stem, dot, extension = name.rpartition(".")
                name = (f"{stem}_{used_names[name]}.{extension}" if dot
                        else f"{name}_{used_names[name]}")
            else:
                used_names[name] = 1
            items.append({"filename": name, "original_name": name,
                          "payload": payload})

        if not items:
            self.client.send("Não consegui baixar nenhuma imagem.\n" +
                             "\n".join(failures))
            return

        # One pending batch per day the user sent images: individually sent
        # screenshots join today's waiting batch so review happens by day.
        day_key = f"telegram_day_batch:{reference.isoformat()}"
        batch_id = db.get_setting(day_key)
        if batch_id:
            records = db.get_batch(batch_id)
            if not any(record["status"] == "pending" for record in records):
                batch_id = None
        result = self.ingest.ingest_images(items, reference=reference,
                                           batch_id=batch_id)
        if not result.get("batch_id"):
            detail = "\n".join(result.get("failures") or [])
            self.client.send("Nada pôde ser lido. " + (detail or "Tente outra imagem."))
            return

        batch_id = result["batch_id"]
        db.set_setting(day_key, batch_id)
        card = result.get("card") or db.batch_card(batch_id)
        text, _ = format_batch(batch_id, len(items),
                               card=card, module=self.ingest)
        if failures:
            text += "\n\n" + "\n".join(_escape(f) for f in failures)
        self.client.send(text)

    # --- buttons ------------------------------------------------------

    def handle_callback(self, callback: dict) -> None:
        message = callback.get("message") or {}
        chat_id = str(message.get("chat", {}).get("id", ""))
        if chat_id != self.client.chat_id:
            return
        # Approving moved to the app. Buttons on old messages must not save.
        self.client.answer_callback(callback.get("id", ""),
                                    "Aprovação agora é no app (Import history).")
        self.client.remove_buttons(message)
        self.client.send("Os botões antigos foram desativados. "
                         "Revise e aprove em <b>Import history</b> no app.")
