#!/usr/bin/env python3
"""Commit and push automatically once edits have settled.

Git has no "file saved" event, so this is the closest real equivalent: a small
watcher that notices when any non-ignored file changed, waits for the editing to
stop, runs a fast syntax check, then commits and pushes. A broken edit is never
committed, and nothing is committed mid-merge/rebase.

    tools/autocommit.py --once     one pass, useful for a manual test
    tools/autocommit.py            watch until stopped

`bin/finance autocommit start|stop|status` runs it in the background.

Environment:
    AUTOCOMMIT_QUIET_SECONDS   quiet time before committing   (default 60)
    AUTOCOMMIT_POLL_SECONDS    how often to look for changes  (default 5)
    AUTOCOMMIT_REMOTE          git remote to push to          (default origin)
    AUTOCOMMIT_MESSAGE         fixed commit message prefix    (default "Auto-commit")
"""

from __future__ import annotations

import argparse
import hashlib
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATE_DIR = ROOT / "data"
LOG_FILE = STATE_DIR / "autocommit.log"
PID_FILE = STATE_DIR / "autocommit.pid"

QUIET_SECONDS = float(os.environ.get("AUTOCOMMIT_QUIET_SECONDS", "60"))
POLL_SECONDS = float(os.environ.get("AUTOCOMMIT_POLL_SECONDS", "5"))
REMOTE = os.environ.get("AUTOCOMMIT_REMOTE", "origin")
MESSAGE = os.environ.get("AUTOCOMMIT_MESSAGE", "Auto-commit")

# Set while this program commits, so the post-commit hook does not push twice.
HOOK_GUARD = {"AUTOCOMMIT_NO_HOOK_PUSH": "1"}

# `--once` is run by hand, so echo its result even when stdout is a pipe.
ALWAYS_ECHO = False


def log(message: str) -> None:
    stamp = time.strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{stamp}] {message}"
    # When run in the background stdout already goes to the log file, so only
    # echo to the terminal to avoid writing every line twice.
    if ALWAYS_ECHO or sys.stdout.isatty():
        print(line, flush=True)
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    with LOG_FILE.open("a", encoding="utf-8") as handle:
        handle.write(line + "\n")


def git(*args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", *args], cwd=ROOT, capture_output=True, text=True,
        env={**os.environ, **(env or {})})


def branch() -> str:
    return git("rev-parse", "--abbrev-ref", "HEAD").stdout.strip() or "main"


def fingerprint() -> str:
    """Hash of every non-ignored file's path, size and modification time.

    Content hashing every file would read the whole tree on every poll; size
    plus mtime catches real edits cheaply, and the quiet window covers the rest.
    """
    listed = git("ls-files", "-z", "-c", "-o", "--exclude-standard")
    if listed.returncode != 0:
        return ""
    digest = hashlib.sha256()
    for name in sorted(filter(None, listed.stdout.split("\0"))):
        try:
            stat = (ROOT / name).stat()
        except OSError:
            continue
        digest.update(f"{name}\0{stat.st_size}:{stat.st_mtime_ns}\0".encode())
    return digest.hexdigest()


def has_changes() -> bool:
    return bool(git("status", "--porcelain").stdout.strip())


def ahead_of_remote() -> int:
    count = git("rev-list", "--count", f"HEAD", f"^refs/remotes/{REMOTE}/{branch()}")
    try:
        return int(count.stdout.strip() or 0)
    except ValueError:
        return 0


def operation_in_progress() -> bool:
    """Never commit in the middle of a merge, rebase, revert or bisect."""
    state = ROOT / ".git"
    markers = ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "BISECT_LOG")
    return (any((state / name).exists() for name in markers)
            or (state / "rebase-merge").exists()
            or (state / "rebase-apply").exists())


def compile_check() -> bool:
    """Cheap gate so a half-typed edit is never committed."""
    result = subprocess.run(
        [sys.executable, "-m", "compileall", "-q", "app", "tools"],
        cwd=ROOT, capture_output=True, text=True)
    if result.returncode == 0:
        return True
    detail = (result.stderr or result.stdout).strip().splitlines()
    log("not committing: Python will not compile (" + (detail[-1] if detail else "?") + ")")
    return False


def changed_paths() -> list[str]:
    paths = []
    for line in git("status", "--porcelain").stdout.splitlines():
        path = line[3:].strip()
        if " -> " in path:            # renamed entries read "old -> new"
            path = path.split(" -> ", 1)[1]
        paths.append(path)
    return paths


def commit() -> bool:
    if not compile_check():
        return False
    paths = changed_paths()
    summary = ", ".join(paths[:5]) + (f" (+{len(paths) - 5} more)"
                                      if len(paths) > 5 else "")
    git("add", "-A")
    result = git("commit", "-m", f"{MESSAGE} {time.strftime('%Y-%m-%d %H:%M')}",
                 "-m", summary, env=HOOK_GUARD)
    if result.returncode != 0:
        log("commit failed: " + (result.stderr or result.stdout).strip()[:300])
        return False
    log(f"committed {git('rev-parse', '--short', 'HEAD').stdout.strip()}: {summary}")
    return True


def push() -> bool:
    result = git("push", REMOTE, branch(), env=HOOK_GUARD)
    if result.returncode != 0:
        log("push failed, will retry when files change again: "
            + (result.stderr or result.stdout).strip()[:300])
        return False
    log(f"pushed {branch()} to {REMOTE}")
    return True


def sync() -> bool:
    """Commit any changes and push anything not yet on the remote."""
    if operation_in_progress():
        log("skipping: a merge/rebase is in progress")
        return False
    did_something = False
    if has_changes() and commit():
        did_something = True
    if ahead_of_remote() > 0 and push():
        did_something = True
    return did_something


def watch() -> int:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    PID_FILE.write_text(str(os.getpid()), encoding="utf-8")
    log(f"watching {ROOT} (quiet {QUIET_SECONDS:.0f}s, poll {POLL_SECONDS:.0f}s)")

    stopping = False

    def stop(_signum, _frame):
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)

    seen = fingerprint()
    settled_at: float | None = None
    try:
        while not stopping:
            time.sleep(POLL_SECONDS)
            current = fingerprint()
            if current != seen:
                seen = current
                settled_at = time.monotonic()
                continue
            # Also retry an earlier failed push with no new edits pending.
            if settled_at is None and ahead_of_remote() > 0:
                settled_at = time.monotonic()
            if settled_at is None:
                continue
            if time.monotonic() - settled_at < QUIET_SECONDS:
                continue
            sync()
            settled_at = None
    finally:
        PID_FILE.unlink(missing_ok=True)
        log("stopped")
    return 0


def main() -> int:
    global ALWAYS_ECHO
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--once", action="store_true",
                        help="run a single commit/push pass and exit")
    args = parser.parse_args()
    if args.once:
        ALWAYS_ECHO = True
        if not has_changes() and ahead_of_remote() == 0:
            log("nothing to commit; already in sync")
            return 0
        return 0 if sync() else 1
    return watch()


if __name__ == "__main__":
    raise SystemExit(main())
