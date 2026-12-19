#!/bin/bash
# Status line derived from ~/.config/starship.toml
# format = "[$directory$git_branch$git_status]($style)$character"

input=$(cat)
cwd=$(echo "$input" | jq -r '.workspace.current_dir // .cwd')

BOLD_CYAN='\033[1;36m'
ITALIC_CYAN='\033[3;36m'
CYAN='\033[36m'
RESET='\033[0m'

# --- directory: contract $HOME to ~, keep last 2 path segments (truncation_length = 2) ---
dir_display="$cwd"
case "$cwd" in
  "$HOME") dir_display="~" ;;
  "$HOME"/*) dir_display="~${cwd#$HOME}" ;;
esac

IFS='/' read -ra parts <<< "$dir_display"
clean_parts=()
for p in "${parts[@]}"; do
  [ -n "$p" ] && clean_parts+=("$p")
done
count=${#clean_parts[@]}
if [ "$count" -gt 2 ]; then
  dir_display="…/${clean_parts[$((count-2))]}/${clean_parts[$((count-1))]}"
fi

# --- git branch + git status (skip optional locks, matches [git_status] symbols) ---
git_branch=""
git_status=""
if git -C "$cwd" --no-optional-locks rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  git_branch=$(git -C "$cwd" --no-optional-locks branch --show-current 2>/dev/null)

  ahead=0
  behind=0
  ab=$(git -C "$cwd" --no-optional-locks rev-list --left-right --count 'HEAD...@{u}' 2>/dev/null)
  if [ -n "$ab" ]; then
    ahead=$(echo "$ab" | awk '{print $1+0}')
    behind=$(echo "$ab" | awk '{print $2+0}')
  fi

  status_str=""
  if [ "$ahead" -gt 0 ] && [ "$behind" -gt 0 ]; then
    status_str="⇕⇡${ahead}⇣${behind} "
  elif [ "$ahead" -gt 0 ]; then
    status_str="⇡${ahead} "
  elif [ "$behind" -gt 0 ]; then
    status_str="⇣${behind} "
  fi

  porcelain=$(git -C "$cwd" --no-optional-locks status --porcelain=v1 2>/dev/null)
  has_conflicted=0
  has_untracked=0
  has_modified=0
  while IFS= read -r line; do
    [ -z "$line" ] && continue
    x="${line:0:1}"
    y="${line:1:1}"
    if [ "$x" = "U" ] || [ "$y" = "U" ] || { [ "$x" = "A" ] && [ "$y" = "A" ]; } || { [ "$x" = "D" ] && [ "$y" = "D" ]; }; then
      has_conflicted=1
    elif [ "$x" = "?" ] && [ "$y" = "?" ]; then
      has_untracked=1
    elif [ "$y" = "M" ]; then
      has_modified=1
    fi
  done <<< "$porcelain"

  [ "$has_conflicted" -eq 1 ] && status_str="${status_str}✖ "
  [ "$has_untracked" -eq 1 ] && status_str="${status_str}? "
  [ "$has_modified" -eq 1 ] && status_str="${status_str}! "
  [ -z "$status_str" ] && status_str="✓ "

  git_status="$status_str"
fi

output=$(printf "${BOLD_CYAN}%s${RESET}" "$dir_display")
if [ -n "$git_branch" ]; then
  output="${output}$(printf "${ITALIC_CYAN}%s ${RESET}" "$git_branch")"
  output="${output}$(printf "${CYAN}%s${RESET}" "$git_status")"
fi
# --- context %, session cost, cache hit ratio of the last API call (fields absent early in a session) ---
IFS='|' read -r ctx_pct cost cache_pct <<< "$(echo "$input" | jq -r '
  (.context_window.current_usage // {}) as $u
  | (($u.input_tokens // 0) + ($u.cache_creation_input_tokens // 0) + ($u.cache_read_input_tokens // 0)) as $in
  | [ (.context_window.used_percentage // "" | if . == "" then "" else floor end),
      (.cost.total_cost_usd // "" | if . == "" then "" else (. * 100 | round / 100) end),
      (if $in > 0 then (($u.cache_read_input_tokens // 0) * 100 / $in | floor) else "" end) ]
  | map(tostring) | join("|")')"
stats=()
[ -n "$ctx_pct" ] && stats+=("ctx ${ctx_pct}%")
[ -n "$cost" ] && stats+=("$(printf '$%.2f' "$cost")")
[ -n "$cache_pct" ] && stats+=("cache ${cache_pct}%")
if [ "${#stats[@]}" -gt 0 ]; then
  joined=$(printf '%s · ' "${stats[@]}")
  [ -z "$git_branch" ] && output="${output} "
  output="${output}$(printf "${ITALIC_CYAN}%s ${RESET}" "${joined% · }")"
fi

output="${output}$(printf "${BOLD_CYAN}❯${RESET}")"

printf "%b" "$output"
