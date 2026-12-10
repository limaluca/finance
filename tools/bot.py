#!/usr/bin/env python3
"""Run the Telegram ingest bot.

    tools/bot.py            poll until stopped
    tools/bot.py --once     process queued updates and exit
    tools/bot.py --no-takeover
                            keep an existing webhook (the bot will be silent)
"""

import argparse
import os
import signal
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import bot as bot_mod, config  # noqa: E402

PID_FILE = config.DATA_DIR / "bot.pid"


def log(message: str) -> None:
    print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {message}", flush=True)


def _running_pid() -> int | None:
    try:
        pid = int(PID_FILE.read_text().strip())
    except (OSError, ValueError):
        return None
    try:
        os.kill(pid, 0)
    except OSError:
        return None
    return pid


def main() -> int:
    parser = argparse.ArgumentParser(description="Telegram screenshot ingest bot.")
    parser.add_argument("--once", action="store_true",
                        help="process queued updates and exit")
    parser.add_argument("--no-takeover", action="store_true",
                        help="do not remove an existing webhook")
    args = parser.parse_args()

    existing = _running_pid()
    if existing and existing != os.getpid():
        log(f"another bot is already running (pid {existing})")
        return 1

    client = bot_mod.Client()
    machine = bot_mod.IngestBot(client, log=log)
    if not args.no_takeover:
        try:
            machine.take_over_webhook()
        except bot_mod.BotError as exc:
            log(f"could not check the webhook: {exc}")
            return 1

    PID_FILE.parent.mkdir(parents=True, exist_ok=True)
    PID_FILE.write_text(str(os.getpid()), encoding="utf-8")

    def stop(_signum, _frame):
        log("stopping…")
        machine.stop()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)

    log("polling Telegram; send screenshots to the bot")
    try:
        return machine.run(once=args.once)
    except bot_mod.BotError as exc:
        log(str(exc))
        return 1
    finally:
        PID_FILE.unlink(missing_ok=True)


if __name__ == "__main__":
    raise SystemExit(main())
