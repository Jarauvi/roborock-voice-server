"""Independent text generation and speech rendering adapters."""
import json
import io
import base64
import binascii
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
    """Generate an announcement through an OpenAI-compatible chat endpoint."""
    cfg = cfg or {}
    engine = cfg.get("engine")
    if engine in (None, "none"):
        raise ValueError("no AI text generator configured")
    if engine != "openai-compatible":
        raise ValueError(f"unsupported AI text engine {engine!r}; use openai-compatible")
    url = cfg.get("url")
    if not url and cfg.get("base_url"):
        url = cfg["base_url"].rstrip("/") + "/chat/completions"
    if not url:
        raise ValueError("configure text_generation.url or text_generation.base_url")
    model = cfg.get("model")
    if not isinstance(model, str) or not model.strip():
        raise ValueError("configure a model for the AI text provider")
    key = _api_key(cfg)
    if cfg.get("key_env") and not key:
        raise ValueError(f"AI API key environment variable {cfg['key_env']!r} is not set")
    ctx = {key: value for key, value in (context or {}).items()
           if isinstance(value, str | int | float | bool | type(None))}
    system = cfg.get("system", "")
    template = cfg.get("prompt_template")
    if not isinstance(template, str) or not template.strip():
        raise ValueError("configure an AI prompt in the event or settings.json")
    values = {**ctx, "event": event, "context": json.dumps(ctx, ensure_ascii=False)}
    user = template.format_map({key: str(value) for key, value in values.items()})
    if "{context}" not in template:
        user += f"\nEvent: {event}\nContext: {values['context']}"
    body = {"model": model,
            "messages": [{"role": "system", "content": system},
                         {"role": "user", "content": user}],
            "max_tokens": cfg.get("max_tokens", 100)}
    if "temperature" in cfg:
        body["temperature"] = cfg["temperature"]
    if "reasoning_effort" in cfg:
        body["reasoning_effort"] = cfg["reasoning_effort"]
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers=headers)
    with urllib.request.urlopen(req, timeout=30) as response:
        data = json.loads(response.read())
    text = data["choices"][0]["message"]["content"]
    if isinstance(text, list):
        text = "".join(part.get("text", "") for part in text
                        if isinstance(part, dict) and part.get("type", "text") == "text")
    if not isinstance(text, str):
        raise ValueError("AI provider returned chat content in an unsupported format")
    text = text.strip()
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


def _mistral_tts(text: str, cfg: dict) -> bytes:
    """Use Mistral's speech endpoint and decode its JSON/base64 WAV response."""
    url = cfg.get("url")
    if not url:
        base_url = cfg.get("base_url", "https://api.mistral.ai/v1")
        url = base_url.rstrip("/") + "/audio/speech"
    model = cfg.get("model")
    if not isinstance(model, str) or not model.strip():
        raise ValueError("configure a model for Mistral TTS")
    voice_id = cfg.get("voice_id") or cfg.get("voice")
    if not isinstance(voice_id, str) or not voice_id.strip():
        raise ValueError("configure a Mistral TTS voice_id")
    response_format = cfg.get("response_format", "wav")
    if response_format != "wav":
        raise ValueError("Mistral TTS must return WAV audio")
    body = {
        "model": model,
        "input": text,
        "voice_id": voice_id,
        "response_format": response_format,
    }
    headers = {"Content-Type": "application/json"}
    key = _api_key(cfg)
    if key:
        headers["Authorization"] = f"Bearer {key}"
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers=headers)
    with urllib.request.urlopen(req, timeout=cfg.get("timeout", 60)) as response:
        result = json.loads(response.read())
    audio_data = result.get("audio_data") if isinstance(result, dict) else None
    if not isinstance(audio_data, str) or not audio_data:
        raise ValueError("Mistral TTS response did not contain audio_data")
    try:
        audio = base64.b64decode(audio_data, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise ValueError("Mistral TTS returned invalid base64 audio_data") from exc
    if not audio.startswith(b"RIFF") or audio[8:12] != b"WAVE":
        raise ValueError("Mistral TTS did not return WAV audio")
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
    if engine == "mistral":
        return _mistral_tts(text, cfg)
    if engine == "online":
        return _online(text, cfg)
    raise ValueError(f"unsupported TTS engine {engine!r}")
