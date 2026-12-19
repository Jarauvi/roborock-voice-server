#!/usr/bin/env python3
"""Interactive local setup for TTS providers and optional monitor events.

This program configures the service, can provision Piper, and can initialize
Roborock authentication. It never connects to the robot or plays audio.
"""
import argparse
import asyncio
import getpass
import json
import os
import subprocess
import sys
import traceback
from pathlib import Path
from urllib.parse import urlsplit

import ai_prompts
import rooms
import server_config
import runtime_paths

DEFAULT_PIPER_VOICE = "en_US-lessac-medium"
DEFAULT_PIPER_DIR = runtime_paths.PIPER_DIR
OPTIONAL_EVENT_TEXT = {
    "battery_low": "My battery is getting low.",
    "docked": "I'm back at my dock.",
    "charging_complete": "I'm fully charged and ready to go.",
    "cleaning_milestone": "Cleaning is making good progress.",
    "cleaning_power_changed": "I'm adjusting my cleaning power.",
}
def ask(prompt, default=""):
    suffix = f" [{default}]" if default else ""
    value = input(f"{prompt}{suffix}: ").strip()
    return value or default


def choose(prompt, options, default=1):
    print(prompt)
    for index, value in enumerate(options, 1):
        marker = " (current)" if index == default else ""
        print(f"  {index}. {value}{marker}")
    while True:
        answer = input(f"Choose 1-{len(options)} [{default}]: ").strip()
        if not answer:
            return default - 1
        if answer.isdigit() and 1 <= int(answer) <= len(options):
            return int(answer) - 1
        print("Enter one of the listed numbers.")


def yes_no(prompt, default=False):
    default_text = "Y/n" if default else "y/N"
    answer = input(f"{prompt} ({default_text}): ").strip().lower()
    return default if not answer else answer in {"y", "yes"}


def voice_dir(set_name, sets_dir):
    return rooms.set_dir(set_name, sets_dir)


def read_json(path, default):
    if not path.is_file():
        return default
    value = json.loads(path.read_text())
    if not isinstance(value, dict):
        raise ValueError(f"{path} must contain a JSON object")
    return value


def write_json(path, value, *, private=False):
    temp = path.with_suffix(path.suffix + ".tmp")
    if private:
        fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(value, indent=2, ensure_ascii=False) + "\n")
    else:
        temp.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n")
    temp.replace(path)
    if private:
        path.chmod(0o600)


def redact(value):
    if isinstance(value, dict):
        return {key: ("<configured>" if key.lower() in {"key", "api_key", "token"} and item
                      else redact(item)) for key, item in value.items()}
    if isinstance(value, list):
        return [redact(item) for item in value]
    return value


def ask_secret(label, current=None):
    if current:
        print(f"{label} is configured; leave blank to keep it, or enter a new value.")
    value = getpass.getpass(f"{label}: ")
    if value:
        return value
    return current or ""


def configure_api_auth(current, label):
    """Choose an API key source without displaying stored credentials."""
    current = current or {}
    default = 1 if current.get("key") else 2 if current.get("key_env") else 3
    choice = choose(f"{label} API key source", [
        "Enter API key securely", "Use environment variable", "No API key",
    ], default)
    if choice == 0:
        key = ask_secret(f"{label} API key", current.get("key"))
        return ({"key": key} if key else {})
    if choice == 1:
        env_name = ask("API key environment variable name (not the key itself)")
        if not env_name:
            raise ValueError("environment variable name cannot be empty")
        return {"key_env": env_name}
    return {}


def configure_tts(set_name, sets_dir, repo_dir):
    settings_path = voice_dir(set_name, sets_dir) / "settings.json"
    config = read_json(settings_path, rooms.DEFAULT_SETTINGS)
    current = config.get("speech") or rooms.DEFAULT_TTS
    current_engine = current.get("engine")
    endpoint = current.get("url") or current.get("base_url") or ""
    if (current_engine == "openai-compatible"
            and str(current.get("model", "")).startswith("voxtral-mini-tts")
            and urlsplit(endpoint).hostname == "api.mistral.ai"):
        current_engine = "mistral"
    choice = choose("Default speech renderer", [
        "Local Piper (recommended)", "OpenAI-compatible speech API",
        "Mistral speech API", "Disabled",
    ], {"piper-local": 1, "openai-compatible": 2, "mistral": 3, "none": 4}
       .get(current_engine, 1))

    if choice == 0:
        current_model = Path(current.get("voice", str(DEFAULT_PIPER_DIR / f"{DEFAULT_PIPER_VOICE}.onnx")))
        model_id = ask("Piper model name (or full .onnx path)",
                       current_model.stem if current_model.suffix == ".onnx" else str(current_model))
        data_dir = Path(ask("Directory for downloaded Piper models", str(DEFAULT_PIPER_DIR))).expanduser()
        if model_id.endswith(".onnx") or Path(model_id).is_absolute():
            model_path = Path(model_id).expanduser()
            voice_name = model_path.stem
        else:
            model_path = data_dir / f"{model_id}.onnx"
            voice_name = model_id
        if not model_path.is_file():
            if not yes_no(f"Install Piper and download {voice_name} now", True):
                raise ValueError(f"Voice model is missing: {model_path}; install it before selecting Piper")
            python_executable = Path(sys.executable)
            project_python = repo_dir / ".venv" / "bin" / "python"
            if project_python.is_file():
                python_executable = project_python
            env = os.environ.copy()
            env.update({
                "ROBOROCK_VOICE_VENV_PYTHON": str(python_executable),
                "ROBOROCK_VOICE_PIPER_DATA_DIR": str(data_dir),
                "ROBOROCK_VOICE_PIPER_VOICE_NAME": voice_name,
            })
            subprocess.run([sys.executable, str(repo_dir / "install_piper.py")], env=env, check=True)
            if not model_path.is_file():
                raise ValueError(f"Piper installer did not create model: {model_path}")
        config["speech"] = {
            "engine": "piper-local", "voice": str(model_path.resolve()),
        }
    elif choice == 1:
        print("Enter the provider's OpenAI-compatible /v1 base URL or full /audio/speech URL.")
        previous_url = current.get("base_url") or current.get("url", "")
        if previous_url.endswith("/audio/speech"):
            previous_url = previous_url[:-len("/audio/speech")]
        base_url = ask("Base URL", previous_url or "https://api.example/v1")
        model = ask("Speech model", current.get("model", ""))
        voice = ask("Speech voice", current.get("voice", ""))
        if not model:
            raise ValueError("Speech model cannot be empty")
        tts_config = {
            "engine": "openai-compatible",
            "model": model, "voice": voice or "alloy", "response_format": "wav",
        }
        if base_url.rstrip("/").endswith("/audio/speech"):
            tts_config["url"] = base_url.rstrip("/")
        else:
            tts_config["base_url"] = base_url.rstrip("/")
        instructions = ask("Voice instructions (optional)", current.get("instructions", ""))
        if instructions:
            tts_config["instructions"] = instructions
        tts_config.update(configure_api_auth(current, "Speech provider"))
        config["speech"] = tts_config
    elif choice == 2:
        print("Mistral speech requests return JSON containing base64 WAV audio; style instructions are not currently supported.")
        previous_url = current.get("base_url") or current.get("url", "")
        if previous_url.endswith("/audio/speech"):
            previous_url = previous_url[:-len("/audio/speech")]
        base_url = ask("Mistral API base URL", previous_url or "https://api.mistral.ai/v1")
        previous_model = current.get("model", "voxtral-mini-tts-3-0")
        if previous_model == "voxtral-mini-tts-3":
            previous_model = "voxtral-mini-tts-3-0"
        model = ask("Mistral speech model", previous_model)
        voice_id = ask("Mistral voice ID", current.get("voice_id") or current.get("voice", "voice_478"))
        if not model or not voice_id:
            raise ValueError("Mistral speech model and voice ID cannot be empty")
        tts_config = {
            "engine": "mistral", "base_url": base_url.rstrip("/"),
            "model": model, "voice_id": voice_id, "response_format": "wav",
        }
        tts_config.update(configure_api_auth(current, "Mistral"))
        config["speech"] = tts_config
    else:
        config["speech"] = {"engine": "none"}

    write_json(settings_path, config, private=True)
    print(f"Saved default TTS settings for voice set '{set_name}'.")


def configure_transport():
    settings = server_config.load()
    choice = choose("Robot connection transport", [
        "Local Roborock server", "Official Roborock cloud",
    ], 2 if settings["transport"] == "roborock-cloud" else 1)
    settings["transport"] = "roborock-cloud" if choice == 1 else "local-server"
    server_config.save(settings)
    if settings["transport"] == "roborock-cloud" and not server_config.CLOUD_SESSION_PATH.is_file():
        print("Cloud mode selected. Use 'Initialize official-cloud login' before starting the service.")
    if settings["transport"] == "local-server" and not server_config.LOCAL_SESSION_PATH.is_file():
        print("Local-server mode selected. Use 'Initialize local-server login' before starting the service.")
    if not server_config.ROBOT_CREDENTIALS_PATH.is_file():
        print("Configure robot device credentials before starting the service.")
    print(f"Saved robot transport: {settings['transport']}.")


async def _login_official_cloud(email):
    from roborock.web_api.auth import AuthApi

    api = AuthApi(email)
    print("Requesting a one-time login code from Roborock by email...")
    await api.request_code()
    code = input("Roborock email code: ").strip()
    if not code:
        raise ValueError("login code cannot be empty")
    user_data = await api.code_login(code)
    base_url = await api.base_url
    server_config.save_cloud_session(user_data, base_url)
    print(f"Saved official-cloud session for {email} at {server_config.CLOUD_SESSION_PATH}.")


def login_official_cloud():
    email = ask("Roborock account email")
    if not email:
        raise ValueError("email cannot be empty")
    asyncio.run(_login_official_cloud(email))


async def _login_local_server(email, base_url, pin):
    import aiohttp
    from roborock.data.containers import UserData

    endpoint = f"{base_url.rstrip('/')}/api/v5/auth/email/login/code"
    print("Authenticating with the configured local protocol email and PIN...")
    try:
        timeout = aiohttp.ClientTimeout(total=20)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.post(endpoint, json={"email": email, "code": pin}) as response:
                body = await response.text()
                status = response.status
    except Exception as exc:
        detail = str(exc).strip() or "no additional error details"
        raise ValueError(
            f"Could not contact the local Roborock login endpoint at "
            f"{urlsplit(base_url).netloc} ({type(exc).__name__}: {detail}). "
            "Check the URL, network access, and TLS certificate."
        ) from exc

    try:
        payload = json.loads(body)
    except json.JSONDecodeError as exc:
        detail = body.strip()[:250] or "empty response"
        raise ValueError(
            f"Local Roborock server returned HTTP {status} with an invalid JSON "
            f"response: {detail}"
        ) from exc
    if not isinstance(payload, dict):
        raise ValueError("Local Roborock server returned an unexpected response format")
    if status < 200 or status >= 300:
        detail = payload.get("detail") or payload.get("error") or payload.get("msg") or payload
        raise ValueError(f"Local Roborock server returned HTTP {status}: {detail}")
    if payload.get("code") != 200:
        detail = payload.get("msg") or payload.get("error") or payload
        raise ValueError(f"Local protocol login was rejected: {detail}")
    data = payload.get("data")
    if not isinstance(data, dict) or not isinstance(data.get("rriot"), dict):
        raise ValueError("Local Roborock server returned incomplete login data (missing rriot)")
    user_data = UserData.from_dict(data)
    server_config.save_local_session(user_data)
    print(f"Saved local-server session for {email} at {server_config.LOCAL_SESSION_PATH}.")


def login_local_server():
    email = ask("Local protocol login email")
    base_url = ask("Local Roborock server base URL (https:// is assumed if omitted)")
    pin = ask_secret("Local protocol PIN (6 digits)")
    if not email or not base_url or not pin:
        raise ValueError("local protocol email, server URL, and PIN are required")
    if len(pin) != 6 or not pin.isdigit():
        raise ValueError("local protocol PIN must contain exactly six digits")
    parsed = _validate_http_base_url(base_url, "Local Roborock server base URL")
    base_url = parsed.geturl().rstrip("/")
    print(f"Using local Roborock server at {parsed.scheme}://{parsed.netloc}.")
    asyncio.run(_login_local_server(email, base_url, pin))


def _validate_http_base_url(value: str, label: str):
    try:
        value = value.strip()
        if "://" not in value:
            value = f"https://{value}"
        parsed = urlsplit(value)
        port = parsed.port
    except ValueError as exc:
        raise ValueError(f"{label} is invalid: {exc}") from exc
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or not parsed.netloc:
        raise ValueError(
            f"{label} must be an absolute http:// or https:// URL with a hostname"
        )
    if parsed.username is not None or parsed.password is not None:
        raise ValueError(f"{label} must not include a username or password")
    if port is not None and not 1 <= port <= 65535:
        raise ValueError(f"{label} has an invalid port")
    return parsed


def configure_robot_credentials():
    try:
        current = server_config.load_robot_credentials()
    except (RuntimeError, ValueError):
        current = {}
    local_key = ask_secret("Robot local key", current.get("local_key"))
    duid = ask("Robot device ID (DUID)", current.get("duid", ""))
    server_config.save_robot_credentials(local_key, duid)
    print(f"Saved robot device credentials privately at {server_config.ROBOT_CREDENTIALS_PATH}.")


def configure_playback_volume():
    settings = server_config.load()
    value = ask("Announcement volume (0-100)", str(settings["announcement_volume"]))
    try:
        level = int(value)
    except ValueError as exc:
        raise ValueError("announcement volume must be an integer from 0 to 100") from exc
    if not 0 <= level <= 100:
        raise ValueError("announcement volume must be from 0 to 100")
    settings["announcement_volume"] = level
    server_config.save(settings)
    print(f"Saved announcement volume: {level}.")


def configure_ai_provider(set_name, sets_dir):
    settings_path = voice_dir(set_name, sets_dir) / "settings.json"
    config = read_json(settings_path, rooms.DEFAULT_SETTINGS)
    current = config.get("text_generation") or {"engine": "none"}
    choice = choose("AI text generation", ["Disabled", "Any OpenAI-compatible chat-completions API"],
                    2 if current.get("engine") == "openai-compatible" else 1)
    if choice == 0:
        config["text_generation"] = {"engine": "none"}
    else:
        endpoint = ask("Chat-completions endpoint URL", current.get("url", "https://api.example/v1/chat/completions"))
        model = ask("Chat model", current.get("model", ""))
        if not endpoint or not model:
            raise ValueError("Chat endpoint and model cannot be empty")
        system = ask("Shared system prompt", current.get("system", ai_prompts.DEFAULT_SYSTEM_PROMPT))
        prompt = ask("Fallback prompt template for unmapped events", current.get("prompt_template", ai_prompts.GENERIC_EVENT_PROMPT))
        max_tokens = ask("Maximum response tokens", str(current.get("max_tokens", 100)))
        try:
            max_tokens = int(max_tokens)
        except ValueError as exc:
            raise ValueError("maximum response tokens must be a positive integer") from exc
        if max_tokens <= 0:
            raise ValueError("maximum response tokens must be a positive integer")
        ai_config = {
            "engine": "openai-compatible", "url": endpoint, "model": model,
            "system": system, "prompt_template": prompt, "max_tokens": max_tokens,
        }
        reasoning_effort = ask(
            "Reasoning effort (optional; enter 'none' to disable where supported)",
            current.get("reasoning_effort", ""),
        )
        if reasoning_effort:
            ai_config["reasoning_effort"] = reasoning_effort
        ai_config.update(configure_api_auth(current, "AI provider"))
        config["text_generation"] = ai_config
    write_json(settings_path, config, private=True)
    print(f"Saved AI text settings for voice set '{set_name}'.")


def _edit_ai_prompt(entry, label, event):
    """Set or clear prompt fields while retaining inherited provider settings."""
    current = entry.get("ai") if isinstance(entry.get("ai"), dict) else {}
    override = dict(current)
    default_template = ai_prompts.event_prompt(event) or ai_prompts.GENERIC_EVENT_PROMPT
    if yes_no(f"Override the shared system prompt for {label}", bool(current.get("system"))):
        value = ask("System prompt override", current.get("system", ""))
        if not value:
            raise ValueError("system prompt override cannot be empty")
        override["system"] = value
    else:
        override.pop("system", None)
    if yes_no(f"Override the shared user prompt template for {label}",
              bool(current.get("prompt_template"))):
        value = ask("Event-specific user prompt template", current.get("prompt_template", default_template))
        if not value:
            raise ValueError("user prompt template override cannot be empty")
        override["prompt_template"] = value
    else:
        override.pop("prompt_template", None)
    if override:
        entry["ai"] = override
    else:
        entry.pop("ai", None)


def configure_event_ai_prompt(set_name, sets_dir):
    events = rooms.load_events_raw(set_name, sets_dir)
    print("Known events:", ", ".join(sorted(events)))
    target = ask("Event key (or obstacle_detected.<type>)")
    if not target:
        raise ValueError("event key cannot be empty")
    if target == "obstacle_detected":
        obstacle = events.setdefault("obstacle_detected", {"default": {}, "by_type": {}})
        if not isinstance(obstacle, dict):
            raise ValueError("events.obstacle_detected must be an object")
        entry = obstacle.setdefault("default", {"strategy": ["ai_tts", "prewritten_tts"],
                                                 "audio": [], "texts": []})
        label = "obstacle_detected default"
        prompt_event = "obstacle_detected"
    elif target.startswith("obstacle_detected."):
        slug = target.split(".", 1)[1].strip()
        if not slug:
            raise ValueError("obstacle type slug cannot be empty")
        obstacle = events.setdefault("obstacle_detected", {"default": {}, "by_type": {}})
        if not isinstance(obstacle, dict):
            raise ValueError("events.obstacle_detected must be an object")
        variants = obstacle.setdefault("by_type", {})
        entry = variants.setdefault(slug, {"strategy": ["ai_tts", "prewritten_tts"],
                                           "audio": [], "texts": []})
        label = f"obstacle type {slug}"
        prompt_event = "obstacle_detected"
    else:
        entry = events.setdefault(target, {"strategy": ["ai_tts", "prewritten_tts"],
                                           "audio": [], "texts": []})
        if not isinstance(entry, dict):
            raise ValueError(f"events.{target} must be an object")
        label = f"event {target}"
        prompt_event = target
    _edit_ai_prompt(entry, label, prompt_event)
    rooms.save_events(events, set_name, sets_dir)
    print(f"Saved AI prompt override for {label}.")


def configure_room_ai_prompt(set_name, sets_dir):
    config = rooms.load_rooms(set_name, sets_dir)
    room_entries = config.setdefault("rooms", {})
    if room_entries:
        print("Configured rooms:", ", ".join(sorted(room_entries)))
    room_id = ask("Room ID")
    if not room_id or not room_id.isdigit():
        raise ValueError("room ID must be an integer")
    room = room_entries.setdefault(room_id, {})
    event = ask("Room event key", "room_entered")
    if not event:
        raise ValueError("room event key cannot be empty")
    event_entries = room.setdefault("events", {})
    entry = event_entries.setdefault(event, {"strategy": ["ai_tts", "prewritten_tts"],
                                             "audio": [], "texts": []})
    if not isinstance(entry, dict):
        raise ValueError(f"rooms.{room_id}.events.{event} must be an object")
    label = f"room {room_id} event {event}"
    _edit_ai_prompt(entry, label, event)
    rooms.save_rooms(config, set_name, sets_dir)
    print(f"Saved AI prompt override for {label}.")


def configure_ai(set_name, sets_dir):
    while True:
        choice = choose("AI configuration", [
            "Configure shared AI provider and system prompt",
            "Configure an event-specific AI prompt",
            "Configure a room-specific AI prompt",
            "Back to setup menu",
        ], 4)
        if choice == 0:
            configure_ai_provider(set_name, sets_dir)
        elif choice == 1:
            configure_event_ai_prompt(set_name, sets_dir)
        elif choice == 2:
            configure_room_ai_prompt(set_name, sets_dir)
        else:
            return


def parse_thresholds(label, current):
    shown = ",".join(str(int(x) if float(x).is_integer() else x) for x in current)
    value = ask(f"{label} thresholds, comma-separated; blank disables", shown)
    if not value:
        return []
    try:
        values = sorted({float(part.strip()) for part in value.split(",") if part.strip()})
    except ValueError as exc:
        raise ValueError("Thresholds must be numbers separated by commas") from exc
    if any(item <= 0 for item in values):
        raise ValueError("Thresholds must be greater than zero")
    return values


def configure_optional_events(set_name, sets_dir):
    events = rooms.load_events_raw(set_name, sets_dir)
    def event_entry(key, default_text, strategy):
        entry = events.setdefault(key, {
            "strategy": strategy, "audio": [], "texts": [default_text],
        })
        if not isinstance(entry, dict):
            raise ValueError(f"events.{key} must be an object")
        return entry

    battery = event_entry("battery_low", OPTIONAL_EVENT_TEXT["battery_low"],
                          ["prewritten_tts", "ai_tts"])
    docked = event_entry("docked", OPTIONAL_EVENT_TEXT["docked"],
                         ["prewritten_tts", "ai_tts"])
    charged = event_entry("charging_complete", OPTIONAL_EVENT_TEXT["charging_complete"],
                          ["prewritten_tts", "ai_tts"])
    milestone = event_entry("cleaning_milestone", OPTIONAL_EVENT_TEXT["cleaning_milestone"],
                            ["ai_tts", "prewritten_tts"])
    fan = event_entry("cleaning_power_changed", OPTIONAL_EVENT_TEXT["cleaning_power_changed"],
                      ["ai_tts", "prewritten_tts"])
    obstacle = events.setdefault("obstacle_detected", {
        "minimum_confidence": 0,
        "default": {"strategy": ["prewritten_tts", "ai_tts"],
                    "audio": [], "texts": ["I noticed an object."]},
        "by_type": {},
    })
    if not isinstance(obstacle, dict):
        raise ValueError("events.obstacle_detected must be an object")
    if "default" not in obstacle:
        obstacle["default"] = {
            key: obstacle.pop(key) for key in ("strategy", "audio", "texts", "tts", "ai")
            if key in obstacle
        }
        obstacle["default"].setdefault("strategy", ["prewritten_tts", "ai_tts"])
        obstacle["default"].setdefault("audio", [])
        obstacle["default"].setdefault("texts", ["I noticed an object."])
    obstacle.setdefault("by_type", {})
    if not isinstance(obstacle.get("default"), dict):
        raise ValueError("events.obstacle_detected.default must be an object")
    battery_thresholds = battery.get("thresholds", [])
    milestone_thresholds = milestone.get("thresholds", {})
    milestone_thresholds = milestone_thresholds if isinstance(milestone_thresholds, dict) else {}
    battery["thresholds"] = parse_thresholds("Battery below percent", battery_thresholds)
    battery["enabled"] = bool(battery["thresholds"])
    docked["enabled"] = yes_no("Announce docking", docked.get("enabled") is True)
    charged["enabled"] = yes_no("Announce fully charged", charged.get("enabled") is True)
    milestone["thresholds"] = {
        "area_m2": parse_thresholds("Cleaning area milestones in m²", milestone_thresholds.get("area_m2", [])),
        "minutes": parse_thresholds("Cleaning time milestones in minutes", milestone_thresholds.get("minutes", [])),
    }
    milestone["enabled"] = bool(milestone["thresholds"]["area_m2"] or milestone["thresholds"]["minutes"])
    fan["enabled"] = yes_no("Announce reported fan power changes", fan.get("enabled") is True)
    confidence = ask("Minimum obstacle confidence to announce (0-100; 0 includes all)",
                     str(obstacle.get("minimum_confidence", 0)))
    try:
        obstacle["minimum_confidence"] = int(confidence)
    except ValueError as exc:
        raise ValueError("Minimum obstacle confidence must be an integer from 0 to 100") from exc
    if not 0 <= obstacle["minimum_confidence"] <= 100:
        raise ValueError("Minimum obstacle confidence must be from 0 to 100")
    rooms.save_events(events, set_name, sets_dir)
    print(f"Saved optional monitor events for voice set '{set_name}'.")


def show_config(set_name, sets_dir):
    directory = voice_dir(set_name, sets_dir)
    settings_path = directory / "settings.json"
    print("\n--- settings.json ---")
    print(json.dumps(redact(read_json(settings_path, rooms.DEFAULT_SETTINGS)),
                     indent=2, ensure_ascii=False))
    print("\n--- voice-server.json ---")
    settings = server_config.load()
    settings["cloud_session"] = "configured" if server_config.CLOUD_SESSION_PATH.is_file() else "not configured"
    settings["local_server_session"] = "configured" if server_config.LOCAL_SESSION_PATH.is_file() else "not configured"
    settings["robot_device_credentials"] = "configured" if server_config.ROBOT_CREDENTIALS_PATH.is_file() else "not configured"
    print(json.dumps(settings, indent=2))
    print(f"Voice set: {set_name}")
    for filename in ("rooms.json", "events.json"):
        path = directory / filename
        print(f"\n--- {filename} ---")
        if not path.is_file():
            print("(not configured)")
            continue
        data = read_json(path, {})
        print(json.dumps(redact(data), indent=2, ensure_ascii=False))


def menu(set_name, sets_dir, repo_dir):
    while True:
        print(f"\nRoborock Voice Server setup — set '{set_name}'")
        choice = choose("Choose a task", [
            "Select robot connection transport",
            "Initialize local-server login",
            "Initialize official-cloud login",
            "Configure robot device credentials",
            "Set announcement volume",
            "Configure default speech renderer",
            "Configure AI text generation",
            "Configure optional status events",
            "Show current configuration",
            "Exit",
        ], 10)
        try:
            if choice == 0:
                configure_transport()
            elif choice == 1:
                login_local_server()
            elif choice == 2:
                login_official_cloud()
            elif choice == 3:
                configure_robot_credentials()
            elif choice == 4:
                configure_playback_volume()
            elif choice == 5:
                configure_tts(set_name, sets_dir, repo_dir)
            elif choice == 6:
                configure_ai(set_name, sets_dir)
            elif choice == 7:
                configure_optional_events(set_name, sets_dir)
            elif choice == 8:
                show_config(set_name, sets_dir)
            else:
                return
        except Exception as exc:
            print(f"Configuration was not completed ({type(exc).__name__}): {exc}",
                  file=sys.stderr)
            if os.environ.get("ROBOROCK_VOICE_DEBUG") == "1":
                traceback.print_exc()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sets-dir", type=Path, default=rooms.SETS_DIR,
                        help="voice-set directory (default: %(default)s)")
    parser.add_argument("--voice-set", help="voice-set name (default: active set)")
    args = parser.parse_args()
    try:
        args.sets_dir.mkdir(parents=True, exist_ok=True)
        if not any(path.is_dir() for path in args.sets_dir.iterdir()):
            bootstrap_default_set(args.sets_dir)
        set_name = args.voice_set or rooms.active_set_name(args.sets_dir)
        voice_dir(set_name, args.sets_dir)
        menu(set_name, args.sets_dir, Path(__file__).resolve().parent)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


def bootstrap_default_set(sets_dir):
    """Create a ready-to-configure runtime set from bundled templates."""
    import shutil
    target = sets_dir / "default"
    target.mkdir(parents=True, exist_ok=True)
    template = Path(__file__).resolve().parent / "examples" / "voice-set"
    for filename in ("settings.json", "events.json", "rooms.json"):
        source = template / filename
        destination = target / filename
        if source.is_file() and not destination.exists():
            shutil.copyfile(source, destination)
    (target / "clips").mkdir(exist_ok=True)
    (sets_dir / "active.txt").write_text("default\n")


if __name__ == "__main__":
    main()
