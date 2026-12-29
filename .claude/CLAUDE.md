# matistack: checks

The root `CLAUDE.md` and `settings.json` are the global ones: `~/.claude` links to them. Put facts about this repo here and in `.claude/settings.json`.

The checkout can be at any path. `./install.sh` links it into `~/.claude` and `~/.local/bin`: run it after a clone and after moving the checkout. A hook reaches the scripts through `~/.claude/matistack`, never through the path of the checkout.

Run from the repo root, cheapest first:

| Check | Command | Time |
|---|---|---|
| Lint | `ruff check .` | 0.01 s |
| Format | `ruff format .` (`--check` to only report) | 0.02 s |
| Test | `python3 -m unittest discover -s tests -q` | 10 s |
| All | `python3 scripts/devflow check` (test, lint, diff-check) | 10 s |

- Typecheck and build: none.
- `ruff` comes from `uv tool install ruff`. `ruff.toml` holds its config and excludes `skills/`.
- After Edit or Write on a `.py` file, a hook formats the file and lints it. A lint error comes back to you as hook output.
- The commit gate runs `devflow check --fast`, which includes the lint.
