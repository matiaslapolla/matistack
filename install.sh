#!/bin/sh
# Links this checkout into ~/.claude and ~/.local/bin. Run it after a clone and after moving the checkout.
set -eu

root=$(cd "$(dirname "$0")" && pwd -P)
claude="$HOME/.claude"
kept=0

# link <target> <link>: replaces a link to an older matistack checkout or a dead one, and keeps anything else
link() {
  if [ -L "$2" ]; then
    old=$(readlink "$2")
    case "$old" in
      "$1") return ;;
      */matistack | */matistack/*) ;;
      *) if [ -e "$2" ]; then echo "kept $2: it links to $old" >&2; kept=1; return; fi ;;
    esac
    rm "$2"
  elif [ -e "$2" ]; then
    echo "kept $2: it is not a link. Move it away and run install.sh again." >&2
    kept=1
    return
  fi
  ln -s "$1" "$2"
  echo "linked $2"
}

for tool in git python3 jq; do
  command -v "$tool" >/dev/null || echo "missing $tool: the hooks and the status line need it" >&2
done

mkdir -p "$claude/skills" "$HOME/.local/bin" "$root/themes"
link "$root" "$claude/matistack"
for name in CLAUDE.md settings.json statusline-command.sh agents reference rules themes; do
  link "$root/$name" "$claude/$name"
done
for skill in "$root"/skills/*/SKILL.md; do
  dir=$(dirname "$skill")
  link "$dir" "$claude/skills/$(basename "$dir")"
done
link "$root/bin/devflow" "$HOME/.local/bin/devflow"

exit "$kept"
