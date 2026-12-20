#!/usr/bin/env python3
"""Install the selected Piper voice into the configured runtime data folder."""
import os
import subprocess
import sys
from pathlib import Path
import runtime_paths

voice = os.environ.get("ROBOROCK_VOICE_PIPER_VOICE_NAME", "en_US-lessac-medium")
data_dir = Path(os.environ.get("ROBOROCK_VOICE_PIPER_DATA_DIR", str(runtime_paths.PIPER_DIR))).expanduser()
data_dir.mkdir(parents=True, exist_ok=True)
subprocess.run([sys.executable, "-m", "piper_tts.download_voices",
                "--data-dir", str(data_dir), voice], check=True)
print(f"Piper voice ready: {data_dir / (voice + '.onnx')}")
