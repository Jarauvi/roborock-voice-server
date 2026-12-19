#!/usr/bin/env bash
set -euo pipefail

repo_dir="$(cd -- "$(dirname -- "$0")" && pwd)"
bootstrap_python="${ROBOROCK_VOICE_BOOTSTRAP_PYTHON:-python3.11}"
venv_dir="${ROBOROCK_VOICE_VENV_DIR:-${VIRTUAL_ENV:-$repo_dir/.venv}}"
venv_python="$venv_dir/bin/python"

if [[ ! -x "$venv_python" ]]; then
  if [[ -e "$venv_dir" ]]; then
    echo "Virtual environment path exists but has no executable Python: $venv_python" >&2
    exit 1
  fi
  "$bootstrap_python" -m venv "$venv_dir"
fi

"$venv_python" -m pip install -r "$repo_dir/requirements.txt"
exec "$venv_python" "$repo_dir/server_setup.py" "$@"
