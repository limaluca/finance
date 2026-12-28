"""Central settings. Everything is overridable by environment variable so the
same code can run on a laptop and on a server without edits."""

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def _load_dotenv(path: Path) -> None:
    """Load simple KEY=VALUE lines from `.env` without overriding the shell.

    The file is gitignored, so a bot token or chat id can live there instead of
    being exported in every terminal. Quotes around a value are optional.
    """
    try:
        contents = path.read_text(encoding="utf-8")
    except OSError:
        return
    for raw in contents.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


_load_dotenv(BASE_DIR / ".env")

DATA_DIR = Path(os.environ.get("FINANCE_DATA_DIR", BASE_DIR / "data"))
UPLOAD_DIR = DATA_DIR / "uploads"
DB_PATH = Path(os.environ.get("FINANCE_DB_PATH", DATA_DIR / "finance.db"))
# Written by `finance start`, so the server can tidy it up when it stops itself.
PID_PATH = Path(os.environ.get("FINANCE_PID_PATH", DATA_DIR / "server.pid"))

# The server stops itself after this many minutes without a page view, so it is
# not left running all day for nothing. 0 keeps it up until you stop it.
IDLE_TIMEOUT_MINUTES = int(os.environ.get("FINANCE_IDLE_TIMEOUT_MINUTES", "60"))

# "auto" picks Apple Vision on macOS and falls back to Tesseract elsewhere.
OCR_ENGINE = os.environ.get("FINANCE_OCR_ENGINE", "auto")
OCR_LANGUAGES = os.environ.get("FINANCE_OCR_LANGUAGES", "pt-BR,en-US").split(",")

# Numeric dates are ambiguous: 03/04 is March 4th in the US and April 3rd
# nearly everywhere else. "DMY" or "MDY".
DATE_ORDER = os.environ.get("FINANCE_DATE_ORDER", "DMY").upper()

CURRENCY = os.environ.get("FINANCE_CURRENCY", "BRL")
CARD_BANKS = ("Inter", "Itaú")
CURRENCY_SYMBOLS = {"BRL": "R$", "USD": "$", "EUR": "€", "GBP": "£"}

MAX_UPLOAD_BYTES = int(os.environ.get("FINANCE_MAX_UPLOAD_BYTES", 20 * 1024 * 1024))
ALLOWED_IMAGE_TYPES = {"image/png", "image/jpeg", "image/webp", "image/heic", "image/heif"}

# Visual style of the app's web interface. The user can switch it in
# Configurações; this env var only decides the default before a choice is saved.
DEFAULT_APP_THEME = os.environ.get("FINANCE_APP_THEME", "calm").strip().lower()

# Visual style of the Telegram summary card: win98, terminal, editorial,
# dashboard or receipt. See `app/cardstyles.py`.
CARD_STYLE = os.environ.get("FINANCE_CARD_STYLE", "win98").strip().lower()

# Always-on Telegram answers: a Cloudflare Worker reads the last snapshot.
# Leave blank to keep everything local; publishing then simply skips the upload.
WORKER_URL = os.environ.get("WORKER_URL", "").strip().rstrip("/")
WORKER_TOKEN = os.environ.get("WORKER_TOKEN", "").strip()
TELEGRAM_WEBHOOK_SECRET = os.environ.get("TELEGRAM_WEBHOOK_SECRET", "").strip()

# One-way publishing of the summary to a private Telegram chat. The token acts
# like a password: keep it in the gitignored .env, never in code.
TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
TELEGRAM_PUBLISH_AFTER_IMPORT = os.environ.get(
    "TELEGRAM_PUBLISH_AFTER_IMPORT", "1").strip().lower() not in ("0", "false", "no")


def currency_symbol(code: str | None = None) -> str:
    return CURRENCY_SYMBOLS.get(code or CURRENCY, code or CURRENCY)


def ensure_dirs() -> None:
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
