"""Independent text generation and speech rendering adapters."""
import json
import io
import os
import threading
import urllib.request
import wave
from pathlib import Path
import runtime_paths

_PIPER_VOICES = {}
_PIPER_LOCK = threading.Lock()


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
    model = (cfg.get("voice") or os.environ.get("ROBOROCK_VOICE_PIPER_VOICE")
             or str(runtime_paths.PIPER_DIR / "en_US-lessac-medium.onnx"))
    model_path = Path(os.path.expanduser(model))
    if not model_path.is_absolute():
        model_path = runtime_paths.PIPER_DIR / model_path
    if not model_path.is_file() and cfg.get("data_dir"):
        candidate = Path(os.path.expanduser(cfg["data_dir"])) / model
        if not candidate.suffix:
            candidate = candidate.with_suffix(".onnx")
        model_path = candidate
    model_path = str(model_path.resolve())
    if not os.path.isfile(model_path):
        raise FileNotFoundError(f"Piper voice model not found: {model_path}")
    try:
        from piper_tts import PiperVoice, SynthesisConfig
    except ImportError as exc:
        raise RuntimeError("Piper is not installed; run install_piper.sh") from exc

    with _PIPER_LOCK:
        voice = _PIPER_VOICES.get(model_path)
        if voice is None:
            voice = PiperVoice.load(model_path)
            _PIPER_VOICES[model_path] = voice
        synthesis = cfg.get("synthesis")
        syn_config = SynthesisConfig(**synthesis) if isinstance(synthesis, dict) and synthesis else None
        with io.BytesIO() as output:
            with wave.open(output, "wb") as wav_file:
                voice.synthesize_wav(text, wav_file, syn_config=syn_config)
            return output.getvalue()


def _online(text: str, cfg: dict) -> bytes:
    req = urllib.request.Request(
        cfg["url"], data=json.dumps({"text": text, "voice": cfg.get("voice", "fi")}).encode(),
        headers={"Content-Type": "application/json",
                 "Authorization": f"Bearer {_api_key(cfg)}"})
    with urllib.request.urlopen(req, timeout=30) as response:
        return response.read()


def _openai_compatible(text: str, cfg: dict) -> bytes:
    """Use the common OpenAI-style POST /v1/audio/speech contract."""
    url = cfg.get("url")
    if not url:
        base_url = cfg.get("base_url")
        if not base_url:
            raise ValueError("configure tts.url or tts.base_url for OpenAI-compatible TTS")
        url = base_url.rstrip("/") + "/audio/speech"
    response_format = cfg.get("response_format", "wav")
    if response_format != "wav":
        raise ValueError("OpenAI-compatible TTS must return WAV audio")
    body = {
        "model": cfg["model"],
        "input": text,
        "voice": cfg.get("voice", "alloy"),
        "response_format": response_format,
    }
    for key in ("instructions", "speed"):
        if key in cfg:
            body[key] = cfg[key]
    headers = {"Content-Type": "application/json"}
    key = _api_key(cfg)
    if key:
        headers["Authorization"] = f"Bearer {key}"
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers=headers)
    with urllib.request.urlopen(req, timeout=cfg.get("timeout", 45)) as response:
        audio = response.read()
    if not audio.startswith(b"RIFF") or audio[8:12] != b"WAVE":
        raise ValueError("TTS endpoint did not return a WAV file")
    return audio


def render_text(text: str, cfg: dict) -> bytes:
    """Render text to WAV bytes; this layer never generates wording."""
    engine = (cfg or {}).get("engine", "none")
    if engine in ("none", None):
        raise ValueError("no TTS engine configured")
    if engine == "piper-local":
        return _piper_local(text, cfg)
    if engine == "openai-compatible":
        return _openai_compatible(text, cfg)
    if engine == "online":
        return _online(text, cfg)
    raise ValueError(f"unsupported TTS engine {engine!r}")
