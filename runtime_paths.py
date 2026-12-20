"""Portable locations for generated data and voice sets."""
import os
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get("ROBOROCK_VOICE_DATA_DIR", ROOT_DIR / "data")).expanduser().resolve()
SETS_DIR = Path(os.environ.get("ROBOROCK_VOICE_SETS_DIR", ROOT_DIR / "voice-sets")).expanduser().resolve()
PIPER_DIR = Path(os.environ.get("ROBOROCK_VOICE_PIPER_DATA_DIR", DATA_DIR / "tts" / "voices")).expanduser().resolve()
