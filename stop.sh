#!/usr/bin/env bash
set -euo pipefail
repo_dir="$(cd -- "$(dirname -- "$0")" && pwd)"
data_dir="${ROBOROCK_VOICE_DATA_DIR:-$repo_dir/data}"
for name in monitor api; do
  pidfile="$data_dir/pids/$name.pid"
  [[ -f "$pidfile" ]] || continue
  pid="$(cat "$pidfile")"
  if kill -0 "$pid" 2>/dev/null; then kill "$pid" && echo "Stopped $name (PID $pid)"; fi
  rm -f "$pidfile"
done
