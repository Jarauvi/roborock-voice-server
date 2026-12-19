#!/usr/bin/env bash
set -euo pipefail
repo_dir="$(cd -- "$(dirname -- "$0")" && pwd)"
python="${ROBOROCK_VOICE_VENV_DIR:-$repo_dir/.venv}/bin/python"
data_dir="${ROBOROCK_VOICE_DATA_DIR:-$repo_dir/data}"
mkdir -p "$data_dir/pids" "$data_dir/logs"
start_one() {
  local name="$1"; shift
  local pidfile="$data_dir/pids/$name.pid"
  if [[ -f "$pidfile" ]] && kill -0 "$(cat "$pidfile")" 2>/dev/null; then
    echo "$name already running (PID $(cat "$pidfile"))"; return
  fi
  nohup "$python" -u "$repo_dir/voice_service.py" "$@" >>"$data_dir/logs/$name.log" 2>&1 &
  echo "$!" > "$pidfile"
  echo "Started $name (PID $!)"
}
start_one api --host 0.0.0.0 --port 8090
start_one monitor --monitor
