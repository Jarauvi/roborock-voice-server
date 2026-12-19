#!/usr/bin/env bash
set -euo pipefail

repo_dir="$(cd -- "$(dirname -- "$0")" && pwd)"
ropso_python="${ROPSO_VENV_PYTHON:-$repo_dir/.venv/bin/python}"
piper_data_dir="${ROPSO_PIPER_DATA_DIR:-/opt/kotikallio/data/roborock/tts/voices}"
piper_voice="${ROPSO_PIPER_VOICE_NAME:-en_US-lessac-medium}"

if [[ ! -x "$ropso_python" ]]; then
  echo "Python environment not found: $ropso_python" >&2
  echo "Set ROPSO_VENV_PYTHON to the service virtualenv's Python executable." >&2
  exit 1
fi

mkdir -p "$piper_data_dir"
"$ropso_python" -m pip install -r "$repo_dir/requirements-tts.txt"
"$ropso_python" -m piper_tts.download_voices --data-dir "$piper_data_dir" "$piper_voice"
echo "Piper voice ready: $piper_data_dir/$piper_voice.onnx"
