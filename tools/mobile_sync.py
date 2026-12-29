#!/usr/bin/env python3
"""Publish or preview the read-only mobile snapshot.

    tools/mobile_sync.py publish   upload the mobile page to the Worker
    tools/mobile_sync.py preview   write data/mobile-preview.html locally
    tools/mobile_sync.py status    show whether the Worker is configured

Run it through `finance mobile ...` so the virtualenv is used.
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import cloud, config, mobile  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Publish or preview the read-only phone app.")
    parser.add_argument("action", nargs="?", default="publish",
                        choices=("publish", "preview", "status"))
    parser.add_argument("--month", metavar="YYYY-MM",
                        help="calendar month to show")
    parser.add_argument("--theme", choices=("calm", "pixel", "win2001"),
                        help="theme for the preview")
    parser.add_argument("--out", metavar="FILE",
                        help="preview output path (default: data/mobile-preview.html)")
    args = parser.parse_args()

    if args.month and not (len(args.month) == 7 and args.month[4] == "-"
                           and args.month.replace("-", "").isdigit()):
        print("error: --month must look like 2026-12", file=sys.stderr)
        return 2

    if args.action == "status":
        state = "configured" if cloud.configured() else "not configured"
        print(f"Worker: {state}")
        if cloud.configured():
            print(f"URL: {config.WORKER_URL}")
            print("Mobile page: / (protected by MOBILE_PASSWORD on the Worker)")
        else:
            print("Add WORKER_URL and WORKER_TOKEN to .env to publish.")
        return 0

    if args.action == "preview":
        target = Path(args.out) if args.out else config.DATA_DIR / "mobile-preview.html"
        target.parent.mkdir(parents=True, exist_ok=True)
        html = mobile.render_mobile(month=args.month, theme=args.theme)
        target.write_text(html, encoding="utf-8")
        print(f"Wrote {target} ({len(html.encode('utf-8'))} bytes).")
        print("Open it locally or install /sw.js to preview tabs and search.")
        return 0

    if not cloud.configured():
        print("error: set WORKER_URL and WORKER_TOKEN in .env first",
              file=sys.stderr)
        return 1
    try:
        result = cloud.upload_mobile(month=args.month, theme=args.theme)
    except cloud.CloudError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(f"Mobile snapshot updated ({result['bytes']} bytes) at {config.WORKER_URL}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
