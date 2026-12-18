"""Independent text generation and speech rendering adapters."""
import json
import os
import shutil
import subprocess
import tempfile
import urllib.request


def _api_key(cfg: dict) -> str:
    env_name = cfg.get("key_env")
    return os.environ.get(env_name, "") if env_name else cfg.get("key", "")


def generate_text(event: str, context: dict, cfg: dict) -> str:
    """Generate a short announcement using an OpenAI-compatible chat API."""
    if (cfg or {}).get("engine") in (None, "none"):
        raise ValueError("no AI text generator configured")
    ctx = {key: value for key, value in (context or {}).items()
           if isinstance(value, str | int | float | bool | type(None))}
    system = cfg.get("system", "Write a brief, natural Finnish robot announcement.")
    template = cfg.get("prompt_template", "Announce event '{event}' with this context: {context}")
    values = {**ctx, "event": event, "context": json.dumps(ctx, ensure_ascii=False)}
    user = template.format_map(values)
    body = {"model": cfg.get("model", "gpt-4o-mini"),
            "messages": [{"role": "system", "content": system},
                         {"role": "user", "content": user}],
            "max_tokens": cfg.get("max_tokens", 100)}
    req = urllib.request.Request(
        cfg["url"], data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json",
                 "Authorization": f"Bearer {_api_key(cfg)}"})
    with urllib.request.urlopen(req, timeout=30) as response:
        data = json.loads(response.read())
    text = data["choices"][0]["message"]["content"].strip()
    if not text:
        raise ValueError("AI text generator returned empty text")
    return text


def _piper_local(text: str, cfg: dict) -> bytes:
    binary = shutil.which(cfg.get("binary", "piper"))
    if not binary:
        raise RuntimeError("piper binary not found")
    voice = cfg.get("voice", "fi_FI-default")
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as out:
            tmp_path = out.name
        subprocess.check_output([binary, "--model", voice, "--output_file", tmp_path],
                                input=text.encode(), stderr=subprocess.DEVNULL)
        with open(tmp_path, "rb") as audio:
            return audio.read()
    finally:
        if tmp_path:
            try:
                import os
                os.unlink(tmp_path)
            except FileNotFoundError:
                pass


def _online(text: str, cfg: dict) -> bytes:
    req = urllib.request.Request(
        cfg["url"], data=json.dumps({"text": text, "voice": cfg.get("voice", "fi")}).encode(),
        headers={"Content-Type": "application/json",
                 "Authorization": f"Bearer {_api_key(cfg)}"})
    with urllib.request.urlopen(req, timeout=30) as response:
        return response.read()


def render_text(text: str, cfg: dict) -> bytes:
    """Render text to WAV bytes; this layer never generates wording."""
    engine = (cfg or {}).get("engine", "none")
    if engine in ("none", None):
        raise ValueError("no TTS engine configured")
    if engine == "piper-local":
        return _piper_local(text, cfg)
    if engine == "online":
        return _online(text, cfg)
    raise ValueError(f"unsupported TTS engine {engine!r}")
