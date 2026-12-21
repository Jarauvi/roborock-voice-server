"""Independent text generation and speech rendering adapters."""
import json
import io
import base64
import binascii
import os
import re
import threading
import urllib.request
import urllib.error
from urllib.parse import quote
import wave
from xml.sax.saxutils import escape
from pathlib import Path
import runtime_paths

_PIPER_VOICES = {}
_PIPER_LOCK = threading.Lock()


def _urlopen(request, *, timeout):
    """Open a provider request and retain safe, bounded HTTP error detail."""
    try:
        return urllib.request.urlopen(request, timeout=timeout)
    except urllib.error.HTTPError as exc:
        try:
            detail = exc.read(2048).decode("utf-8", errors="replace").strip()
        except OSError:
            detail = ""
        # Provider error payloads are useful for diagnosing rejected fields. Keep
        # them short and remove credential-shaped values before they reach logs.
        detail = re.sub(r"(?i)(bearer\s+)[A-Za-z0-9._~+/-]+=*", r"\1[redacted]", detail)
        detail = re.sub(r"(?i)(api[_ -]?key\s*[:=]\s*)[^\s,}\"]+", r"\1[redacted]", detail)
        detail = re.sub(r"\s+", " ", detail)[:600]
        message = f"HTTP {exc.code} {exc.reason}"
        if detail:
            message += f": {detail}"
        raise RuntimeError(message) from exc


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
    with _urlopen(req, timeout=30) as response:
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
    with _urlopen(req, timeout=30) as response:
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
    with _urlopen(req, timeout=cfg.get("timeout", 45)) as response:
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
    if "expressiveness" in cfg:
        value = cfg["expressiveness"]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not 1 <= value <= 4:
            raise ValueError("Mistral expressiveness must be a number from 1 to 4")
        body["expressiveness"] = value
    if "phoneme_hints" in cfg:
        hints = cfg["phoneme_hints"]
        if (not isinstance(hints, dict)
                or any(not isinstance(word, str) or not isinstance(phonemes, list)
                       or any(not isinstance(phoneme, str) for phoneme in phonemes)
                       for word, phonemes in hints.items())):
            raise ValueError("Mistral phoneme_hints must map words to lists of phoneme strings")
        body["phoneme_hints"] = hints
    if "watermarking" in cfg:
        if not isinstance(cfg["watermarking"], bool):
            raise ValueError("Mistral watermarking must be a boolean")
        body["watermarking"] = cfg["watermarking"]
    headers = {"Content-Type": "application/json"}
    key = _api_key(cfg)
    if key:
        headers["Authorization"] = f"Bearer {key}"
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers=headers)
    with _urlopen(req, timeout=cfg.get("timeout", 60)) as response:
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


def _elevenlabs_tts(text: str, cfg: dict) -> bytes:
    """Use ElevenLabs speech generation and request a WAV the robot can play."""
    voice_id = cfg.get("voice_id")
    if not isinstance(voice_id, str) or not voice_id.strip():
        raise ValueError("configure an ElevenLabs voice_id")
    output_format = cfg.get("output_format", "wav_24000")
    if not isinstance(output_format, str) or not output_format.startswith("wav_"):
        raise ValueError("ElevenLabs output_format must be a WAV format such as wav_24000")
    base_url = cfg.get("base_url", "https://api.elevenlabs.io/v1")
    url = (cfg.get("url") or base_url.rstrip("/") + "/text-to-speech/"
           + quote(voice_id, safe=""))
    url += ("&" if "?" in url else "?") + "output_format=" + quote(output_format, safe="")
    body = {"text": text, "model_id": cfg.get("model", "eleven_multilingual_v2")}
    settings = cfg.get("voice_settings", {})
    if not isinstance(settings, dict):
        raise ValueError("ElevenLabs voice_settings must be an object")
    allowed = {"stability", "similarity_boost", "style", "use_speaker_boost", "speed"}
    unknown = set(settings) - allowed
    if unknown:
        raise ValueError(f"unsupported ElevenLabs voice_settings: {', '.join(sorted(unknown))}")
    for field in ("stability", "similarity_boost", "style"):
        value = settings.get(field)
        if value is not None and (isinstance(value, bool) or not isinstance(value, (int, float))
                                  or not 0 <= value <= 1):
            raise ValueError(f"ElevenLabs {field} must be a number from 0 to 1")
    speed = settings.get("speed")
    if speed is not None and (isinstance(speed, bool) or not isinstance(speed, (int, float))
                              or not 0.7 <= speed <= 1.2):
        raise ValueError("ElevenLabs speed must be a number from 0.7 to 1.2")
    speaker_boost = settings.get("use_speaker_boost")
    if speaker_boost is not None and not isinstance(speaker_boost, bool):
        raise ValueError("ElevenLabs use_speaker_boost must be a boolean")
    if settings:
        body["voice_settings"] = settings
    if "language_code" in cfg:
        body["language_code"] = cfg["language_code"]
    headers = {"Content-Type": "application/json"}
    key = _api_key(cfg)
    if key:
        headers["xi-api-key"] = key
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers=headers)
    with _urlopen(req, timeout=cfg.get("timeout", 60)) as response:
        audio = response.read()
    if not audio.startswith(b"RIFF") or audio[8:12] != b"WAVE":
        raise ValueError("ElevenLabs endpoint did not return WAV audio")
    return audio


def _azure_speech_tts(text: str, cfg: dict) -> bytes:
    """Synthesize Azure Speech SSML directly as RIFF/WAV PCM."""
    region = cfg.get("region")
    voice = cfg.get("voice", "en-US-AriaNeural")
    locale = cfg.get("locale", "en-US")
    if not isinstance(region, str) or not region.strip():
        raise ValueError("configure an Azure Speech region")
    if not re.fullmatch(r"[a-z0-9-]+", region, re.IGNORECASE):
        raise ValueError("Azure Speech region must contain only letters, numbers, and hyphens")
    if not isinstance(voice, str) or not voice.strip():
        raise ValueError("configure an Azure Speech voice")
    output_format = cfg.get("output_format", "riff-24khz-16bit-mono-pcm")
    if output_format not in {
        "riff-8khz-16bit-mono-pcm", "riff-22050hz-16bit-mono-pcm",
        "riff-24khz-16bit-mono-pcm", "riff-44100hz-16bit-mono-pcm",
        "riff-48khz-16bit-mono-pcm",
    }:
        raise ValueError("Azure Speech output_format must be a supported RIFF PCM format")
    style_degree = cfg.get("style_degree")
    if style_degree is not None and (
            isinstance(style_degree, bool) or not isinstance(style_degree, (int, float))
            or not 0.01 <= style_degree <= 2):
        raise ValueError("Azure Speech style_degree must be a number from 0.01 to 2")
    xml_attr = lambda value: escape(str(value), {'"': "&quot;", "'": "&apos;"})
    content = escape(text)
    rate = cfg.get("rate")
    pitch = cfg.get("pitch")
    volume = cfg.get("volume")
    prosody = "".join(f' {name}="{xml_attr(value)}"' for name, value in
                      (("rate", rate), ("pitch", pitch), ("volume", volume))
                      if value is not None)
    if prosody:
        content = f"<prosody{prosody}>{content}</prosody>"
    style = cfg.get("style")
    if style:
        attributes = f' style="{xml_attr(style)}"'
        if cfg.get("style_degree") is not None:
            attributes += f' styledegree="{xml_attr(cfg["style_degree"])}"'
        if cfg.get("role"):
            attributes += f' role="{xml_attr(cfg["role"])}"'
        content = f"<mstts:express-as{attributes}>{content}</mstts:express-as>"
    ssml = (f'<speak version="1.0" xml:lang="{xml_attr(locale)}" '
            'xmlns:mstts="https://www.w3.org/2001/mstts">'
            f'<voice name="{xml_attr(voice)}">{content}</voice></speak>')
    url = cfg.get("url") or f"https://{region}.tts.speech.microsoft.com/cognitiveservices/v1"
    headers = {
        "Content-Type": "application/ssml+xml",
        "X-Microsoft-OutputFormat": output_format,
        "User-Agent": "Roborock-Voice-Server",
    }
    key = _api_key(cfg)
    if key:
        headers["Ocp-Apim-Subscription-Key"] = key
    req = urllib.request.Request(url, data=ssml.encode(), headers=headers)
    with _urlopen(req, timeout=cfg.get("timeout", 60)) as response:
        audio = response.read()
    if not audio.startswith(b"RIFF") or audio[8:12] != b"WAVE":
        raise ValueError("Azure Speech endpoint did not return RIFF/WAV audio")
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
    if engine == "elevenlabs":
        return _elevenlabs_tts(text, cfg)
    if engine == "azure-speech":
        return _azure_speech_tts(text, cfg)
    if engine == "online":
        return _online(text, cfg)
    raise ValueError(f"unsupported TTS engine {engine!r}")
