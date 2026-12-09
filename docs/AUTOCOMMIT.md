# Automatic commits

The app has an optional watcher that commits and pushes by itself once you stop
editing, plus a git hook that pushes every commit straight away.

```sh
finance autocommit start     # install the hook and start the watcher
finance autocommit status    # is it running, is the hook installed, last log lines
finance autocommit stop      # pause it
finance autocommit once      # commit and push now, without starting the watcher
```

## How the watcher decides to commit

1. It polls every 5 seconds for a change in any file git does not ignore.
2. It waits until **60 seconds** pass with no further change, so a half-finished
   edit is not committed.
3. It runs `python -m compileall app tools`. If the code will not compile, it
   refuses to commit and logs why.
4. It stages everything, commits with a timestamped message listing the files,
   and pushes to `origin`.
5. A merge, rebase, cherry-pick or bisect stops it until that finishes.

Nothing under `data/` is ever committed: the database, screenshots and backups
stay on this machine (they are in `.gitignore`).

## The git hook

`finance autocommit start` installs `.git/hooks/post-commit`, so a commit you
make by hand is pushed immediately. The hook never fails a commit: an offline
push is only reported and the watcher retries later.

## Settings

Environment variables, read when the watcher starts:

| Variable | Default | Meaning |
|---|---|---|
| `AUTOCOMMIT_QUIET_SECONDS` | `60` | seconds of quiet before committing |
| `AUTOCOMMIT_POLL_SECONDS` | `5` | how often to look for changes |
| `AUTOCOMMIT_REMOTE` | `origin` | remote to push to |
| `AUTOCOMMIT_MESSAGE` | `Auto-commit` | commit message prefix |

## Turning it off

`finance autocommit stop` stops the watcher. To stop the hook pushing every
manual commit, remove `.git/hooks/post-commit`, or run a single commit with
`AUTOCOMMIT_NO_HOOK_PUSH=1 git commit ...`.

The log lives at `data/autocommit.log`.
