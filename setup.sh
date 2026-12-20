#!/usr/bin/env bash
set -euo pipefail

repo_dir="$(cd -- "$(dirname -- "$0")" && pwd)"
bootstrap_python="${ROBOROCK_VOICE_BOOTSTRAP_PYTHON:-python3.13}"
venv_dir="${ROBOROCK_VOICE_VENV_DIR:-${VIRTUAL_ENV:-$repo_dir/.venv}}"
venv_python="$venv_dir/bin/python"

if [[ -x "$venv_python" ]]; then
  current_python="$("$venv_python" -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')"
  if [[ "$current_python" != "3.13" ]]; then
    echo "Upgrading existing virtual environment from Python $current_python to 3.13."
    "$bootstrap_python" -m venv --upgrade "$venv_dir"
  fi
elif [[ -e "$venv_dir" ]]; then
  echo "Virtual environment path exists but has no executable Python: $venv_python" >&2
  exit 1
else
  "$bootstrap_python" -m venv "$venv_dir"
fi

"$venv_python" -m pip install --upgrade --force-reinstall -r "$repo_dir/requirements.txt"
exec "$venv_python" "$repo_dir/server_setup.py" "$@"
