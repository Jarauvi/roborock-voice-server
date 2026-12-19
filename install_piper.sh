#!/usr/bin/env bash
set -euo pipefail

repo_dir="$(cd -- "$(dirname -- "$0")" && pwd)"
python_executable="${ROBOROCK_VOICE_VENV_PYTHON:-$repo_dir/.venv/bin/python}"
piper_data_dir="${ROBOROCK_VOICE_PIPER_DATA_DIR:-$repo_dir/data/tts/voices}"
piper_voice="${ROBOROCK_VOICE_PIPER_VOICE_NAME:-en_US-lessac-medium}"

if [[ ! -x "$python_executable" ]]; then
  echo "Python environment not found: $python_executable" >&2
  echo "Set ROBOROCK_VOICE_VENV_PYTHON to the service virtualenv's Python executable." >&2
  exit 1
fi

mkdir -p "$piper_data_dir"
"$python_executable" -m pip install -r "$repo_dir/requirements.txt"
"$python_executable" -m piper_tts.download_voices --data-dir "$piper_data_dir" "$piper_voice"
echo "Piper voice ready: $piper_data_dir/$piper_voice.onnx"
