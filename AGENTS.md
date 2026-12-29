# Agent instructions

Read `docs/conventions.md` before changing code.

## Required before releasing any change to the user

For every bug fix, improvement or enhancement:

1. Add or update a regression check in the matching `tools/check_*.py` suite.
   The check must reproduce the bug or assert the new behavior.
2. For UI or JavaScript changes, verify the rendered page contains the script and
   exercise the interaction in a browser, including checking for console errors.
   Looking for a function name in the HTML is not sufficient.
3. Run `./bin/finance check` and require every suite to pass.
4. Restart the app (`./bin/finance restart`) and the bot when relevant, then
   verify the live page or endpoint.
5. Only after all checks pass, report the change as ready and summarize what was
   tested.

## Product and design context

Read `PRODUCT.md` before product/behavior changes and `DESIGN.md` before any UI
change. `.impeccable/design.json` is the machine-readable design sidecar.
Preserve all three themes (Calm default, Pixel, Windows 98) and verify UI edits
with the Impeccable detector/alignment checks plus a browser before release.
