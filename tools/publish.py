#!/usr/bin/env python3
"""Publish the financial summary to Telegram.

    tools/publish.py              send the plain text summary (default)
    tools/publish.py --image      send the card image instead
    tools/publish.py --dry-run    print the text (or write data/preview.png)
    tools/publish.py --force      send even if nothing changed
    tools/publish.py --month 2026-12

Run it through `finance publish` so the virtualenv is used.
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import cardstyles, chart, cloud, config, snapshot, telegram  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Send the monthly summary to Telegram.")
    parser.add_argument("--dry-run", action="store_true",
                        help="render without sending (writes data/preview.png)")
    parser.add_argument("--force", action="store_true",
                        help="send even when the summary is unchanged")
    parser.add_argument("--text", action="store_true",
                        help="send the plain text summary (the default)")
    parser.add_argument("--image", action="store_true",
                        help="send the card image instead of text")
    parser.add_argument("--style", choices=cardstyles.STYLES,
                        help="card style for --image (default: FINANCE_CARD_STYLE)")
    parser.add_argument("--month", metavar="YYYY-MM",
                        help="calendar month to summarise (default: this month)")
    args = parser.parse_args()

    if args.month and not (len(args.month) == 7 and args.month[4] == "-"
                           and args.month.replace("-", "").isdigit()):
        print("error: --month must look like 2026-12", file=sys.stderr)
        return 2

    image = args.image and not args.text
    style = args.style or config.CARD_STYLE or chart.DEFAULT_STYLE
    if args.style and not image:
        print("error: --style only applies together with --image", file=sys.stderr)
        return 2
    if args.dry_run:
        view = snapshot.build_view(args.month)
        if image:
            png = chart.render_summary_png(view, style=style)
            target = config.DATA_DIR / "preview.png"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(png)
            print(f"Wrote {target} ({len(png)} bytes, 1080x1440, style {style}).")
            print()
            print(chart.caption_for(view))
        else:
            print(snapshot.to_plain(snapshot.render_text(view)))
        return 0

    try:
        result = telegram.publish(month=args.month, force=args.force,
                                  image=image, style=style)
    except telegram.TelegramError as exc:
        mobile = cloud.sync_mobile_best_effort()
        if mobile.get("uploaded"):
            print(f"Mobile snapshot updated ({mobile['bytes']} bytes).")
        print(f"error: {exc}", file=sys.stderr)
        return 1

    mobile = cloud.sync_mobile_best_effort()
    if mobile.get("uploaded"):
        print(f"Mobile snapshot updated ({mobile['bytes']} bytes).")
    if result.get("sent"):
        if result.get("mode") == "image":
            print(f"Sent the card ({result['chars']} caption characters).")
        else:
            print(f"Sent the summary ({result['chars']} characters).")
    else:
        print("Nothing sent: the summary is unchanged since last time. "
              "Use --force to send it again.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
