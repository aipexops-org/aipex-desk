#!/usr/bin/env bash
# Sends a prompt to Claude in a tmux session. Starts the session in the current folder if it is missing.
#   t p [--model m] <name> "text"   (-f <file> or - for stdin)

set -euo pipefail

INPUT_BOX=$'^\xe2\x9d\xaf\xc2\xa0'   # "❯" + nbsp: Claude Code's empty input line

pane()     { tmux capture-pane -p -t "=$1:"; }
has_box()  { pane "$1" | LC_ALL=C grep -q "$INPUT_BOX"; }
is_busy()  { pane "$1" | grep -q "esc to interrupt"; }

start_claude() {
  local name="$1" model="${2:-}" waited=0
  tmux new-session -d -s "$name" -c "$PWD"
  tmux send-keys -t "=$name:" "claude${model:+ --model $model}" Enter
  until has_box "$name"; do
    if [ "$waited" -ge 60 ]; then
      if pane "$name" | grep -qi "trust"; then
        echo "t p: $name is asking to trust the folder; attach (tmux attach -t $name), answer, then retry" >&2
      else
        echo "t p: Claude in $name not ready after 60s; prompt not sent (attach: tmux attach -t $name)" >&2
      fi
      exit 1
    fi
    sleep 1; waited=$((waited + 1))
  done
  sleep 1   # let the input box settle before pasting
}

send_prompt() {
  local model=""
  if [ "${1:-}" = --model ]; then model="${2:?usage: t p --model <model> <name> \"prompt\"}"; shift 2; fi
  local name="${1:?usage: t p [--model <model>] <name> \"prompt\" | -f <file> | -}" prompt cmd
  case "${2:-}" in
    -f) [ -r "${3:-}" ] || { echo "t p: can't read file '${3:-}'" >&2; exit 1; }
        prompt=$(cat "$3") ;;
    -)  prompt=$(cat) ;;
    *)  prompt="${2:-}" ;;
  esac
  [ -n "${prompt//[[:space:]]/}" ] || { echo "t p: empty prompt" >&2; exit 1; }

  if tmux has-session -t "=$name" 2>/dev/null; then
    cmd=$(tmux display -p -t "=$name:" '#{pane_current_command}')
    case "$cmd" in
      bash|zsh|sh|fish) echo "t p: $name is a plain shell, not Claude; not sent" >&2; exit 1 ;;
    esac
    has_box "$name" || { echo "t p: $name doesn't show Claude's input box (running $cmd, or waiting on a question); not sent" >&2; exit 1; }
  else
    start_claude "$name" "$model"
  fi

  is_busy "$name" && echo "$name is busy; prompt queued"

  tmp=$(mktemp); buf="t-p-$$"   # globals: the EXIT trap uses them
  trap 'rm -f "$tmp"; tmux delete-buffer -b "$buf" 2>/dev/null || true' EXIT
  printf '%s' "$prompt" > "$tmp"
  tmux load-buffer -b "$buf" "$tmp"
  tmux paste-buffer -p -d -b "$buf" -t "=$name:"
  sleep 0.5
  tmux send-keys -t "=$name:" Enter

  echo "sent to $name (attach: tmux attach -t $name)"
}

case "${1:-}" in
  p) shift; send_prompt "$@" ;;
  *) echo 'usage: t p [--model <model>] <name> "prompt" | -f <file> | -' >&2; exit 1 ;;
esac
