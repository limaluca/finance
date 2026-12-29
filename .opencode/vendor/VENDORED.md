# Vendored OpenCode plugins

Project-local copies of these upstream projects, loaded from `opencode.json`:

- `superpowers/` — https://github.com/obra/superpowers (v7.1.0, commit `522986dabe61efd8bee711a6ffe30df679cf6195`, MIT).
  Registers the Superpowers skills and injects its `using-superpowers` bootstrap.
- `ponytail/` — https://github.com/DietrichGebert/ponytail (v5.4.0, commit `c01848810e995f356b91dfcf5d1d24fa8c5dda67`, MIT).
  Registers the Ponytail skills and `/ponytail*` commands, and injects the lazy-senior-dev ruleset.

Only the runtime files needed by OpenCode are vendored (plugin code, skills, commands,
Ponytail's instruction/config helpers, licenses). To update, replace the respective
vendor folder from a fresh upstream checkout with the same layout.

Also installed at project level:

- `../skills/impeccable/` and `../commands/impeccable.md` — https://github.com/pbakaus/impeccable
  (v4.13.22, commit `814eac1833422d0d17069e36d81cffcf32acd73e`, Apache-2.0).
  OpenCode copies the skill, references, engine scripts and the `/impeccable` command.
