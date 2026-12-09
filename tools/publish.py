#!/usr/bin/env python3
"""Publish the financial summary to Telegram.

    tools/publish.py              send now (skips an identical summary)
    tools/publish.py --dry-run    print exactly what would be sent
    tools/publish.py --force      send even if nothing changed
    tools/publish.py --month 2026-12

Run it through `finance publish` so the virtualenv is used.
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import snapshot, telegram  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Send the monthly summary to Telegram.")
    parser.add_argument("--dry-run", action="store_true",
                        help="print the message instead of sending it")
    parser.add_argument("--force", action="store_true",
                        help="send even when the summary is unchanged")
    parser.add_argument("--month", metavar="YYYY-MM",
                        help="calendar month to summarise (default: this month)")
    args = parser.parse_args()

    if args.month and not (len(args.month) == 7 and args.month[4] == "-"
                           and args.month.replace("-", "").isdigit()):
        print("error: --month must look like 2026-12", file=sys.stderr)
        return 2

    if args.dry_run:
        print(snapshot.to_plain(snapshot.render_text(
            snapshot.build_view(args.month))))
        return 0

    try:
        result = telegram.publish(month=args.month, force=args.force)
    except telegram.TelegramError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    if result.get("sent"):
        print(f"Sent the summary ({result['chars']} characters).")
    else:
        print("Nothing sent: the summary is unchanged since last time. "
              "Use --force to send it again.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
