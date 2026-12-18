"""Pluggable TTS / text-generation engines.

Engines are configured per voice set (default_tts) or per room (tts):
  {"engine": "piper-local", "voice": "fi_FI-harri-...", "binary": "piper"}
  {"engine": "online", "url": "https://tts.example/api", "key": "...", "voice": "fi"}
  {"engine": "ai", "url": "https://llm.example/v1/chat/completions", "key": "...",
   "model": "...", "system": "Generate a short Finnish robot announcement."}

render_text() returns WAV bytes. generate_text() turns an event + room into a
fresh text via an AI API (used when a room has no prewritten texts).
"""
import json
import shutil
import subprocess
import tempfile
import urllib.request


def _piper_local(text: str, cfg: dict) -> bytes:
    binary = shutil.which(cfg.get("binary", "piper"))
    if not binary:
        raise RuntimeError("piper binary not found; install piper or set engine to online/ai")
    voice = cfg.get("voice", "fi_FI-default")
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as out:
        subprocess.check_output([binary, "--model", voice, "--output_file", out.name],
                                  input=text.encode(), stderr=subprocess.DEVNULL)
        return open(out.name, "rb").read()


def _online(text: str, cfg: dict) -> bytes:
    req = urllib.request.Request(
        cfg["url"], data=json.dumps({"text": text, "voice": cfg.get("voice", "fi")}).encode(),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {cfg.get('key','')}"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read()


def render_text(text: str, cfg: dict) -> bytes:
    engine = (cfg or {}).get("engine", "none")
    if engine in ("none", None):
        raise ValueError("no TTS engine configured")
    if engine == "piper-local":
        return _piper_local(text, cfg)
    if engine == "online":
        return _online(text, cfg)
    raise ValueError(f"render_text: engine {engine!r} only generates text; use generate_text + online/piper-local")


def generate_text(event: str, room_name: str, cfg: dict) -> str:
    """Ask an AI API for a short Finnish announcement text for an event."""
    if (cfg or {}).get("engine") != "ai":
        raise ValueError("generate_text requires engine 'ai'")
    body = {
        "model": cfg.get("model", "gpt-4o-mini"),
        "messages": [
            {"role": "system", "content": cfg.get("system", "Kirjoita hyvin lyhyt suomenkielinen robotti-ilmoitus.")},
            {"role": "user", "content": f"Tapahtuma: {event}. Huone: {room_name}. Vastaa vain tekstillä."},
        ],
    }
    req = urllib.request.Request(
        cfg["url"], data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {cfg.get('key','')}"})
    with urllib.request.urlopen(req, timeout=30) as r:
        data = json.loads(r.read())
    return data["choices"][0]["message"]["content"].strip()
