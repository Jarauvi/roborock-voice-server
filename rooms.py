"""Voice-set configuration and mode-aware announcement resolution.

Each event or room can choose randomized AI prompt, prewritten TTS, and audio
variants. Resolution prefers AI, then TTS, then audio.
"""
import json
import random
from collections import defaultdict
from pathlib import Path
import runtime_paths

SETS_DIR = runtime_paths.SETS_DIR
DEFAULT_TTS = {
    "engine": "piper-local",
    "voice": str(runtime_paths.PIPER_DIR / "en_US-lessac-medium.onnx"),
}
_DEFAULT_SETTINGS_PATH = (Path(__file__).resolve().parent / "voice-sets" / "default"
                          / "settings.json")
DEFAULT_SETTINGS = json.loads(_DEFAULT_SETTINGS_PATH.read_text())
DEFAULT_SETTINGS["speech"] = {**DEFAULT_TTS, **DEFAULT_SETTINGS.get("speech", {})}


def active_set_name(sets_dir: Path = SETS_DIR) -> str:
    try:
        name = (sets_dir / "active.txt").read_text().strip()
    except OSError:
        name = ""
    if name and (sets_dir / name / "events.json").is_file():
        return name
    available = [p.name for p in sets_dir.iterdir() if p.is_dir()]
    if not available:
        raise FileNotFoundError("no voice sets found")
    return available[0]


def set_dir(name: str, sets_dir: Path = SETS_DIR) -> Path:
    path = (sets_dir / name).resolve()
    if sets_dir.resolve() not in path.parents or not path.is_dir():
        raise FileNotFoundError(f"unknown set {name!r}")
    return path


def available_sets(sets_dir: Path = SETS_DIR) -> list[str]:
    """Return voice sets that have an events definition and can be activated."""
    if not sets_dir.is_dir():
        return []
    return sorted(path.name for path in sets_dir.iterdir()
                  if path.is_dir() and (path / "events.json").is_file())


def activate_set(name: str, sets_dir: Path = SETS_DIR) -> str:
    """Select an existing voice set without modifying any of its files."""
    if name not in available_sets(sets_dir):
        raise FileNotFoundError(f"unknown voice set {name!r}")
    (sets_dir / "active.txt").write_text(name + "\n")
    return name


def rooms_file(name: str, sets_dir: Path = SETS_DIR) -> Path:
    return set_dir(name, sets_dir) / "rooms.json"


def settings_file(name: str, sets_dir: Path = SETS_DIR) -> Path:
    return set_dir(name, sets_dir) / "settings.json"


def load_settings(name: str | None = None, sets_dir: Path = SETS_DIR) -> dict:
    """Load voice-set-wide speech providers."""
    name = name or active_set_name(sets_dir)
    path = settings_file(name, sets_dir)
    if path.is_file():
        value = json.loads(path.read_text())
        if not isinstance(value, dict) or set(value) != {"speech", "text_generation"}:
            raise ValueError(f"{path} must contain speech and text_generation objects")
        if not all(isinstance(value[key], dict) for key in ("speech", "text_generation")):
            raise ValueError(f"{path} speech and text_generation values must be objects")
        return {
            "speech": {**DEFAULT_SETTINGS["speech"], **value["speech"]},
            "text_generation": {
                **DEFAULT_SETTINGS["text_generation"], **value["text_generation"]
            },
        }
    return json.loads(json.dumps(DEFAULT_SETTINGS))


def save_settings(cfg: dict, name: str | None = None, sets_dir: Path = SETS_DIR) -> None:
    name = name or active_set_name(sets_dir)
    settings_file(name, sets_dir).write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n")


def load_rooms(name: str | None = None, sets_dir: Path = SETS_DIR) -> dict:
    name = name or active_set_name(sets_dir)
    f = rooms_file(name, sets_dir)
    if f.is_file():
        value = json.loads(f.read_text())
        if not isinstance(value, dict) or set(value) != {"rooms"} or not isinstance(value["rooms"], dict):
            raise ValueError(f"{f} must contain only a rooms object")
        return value
    return {"rooms": {}}


def save_rooms(cfg: dict, name: str | None = None, sets_dir: Path = SETS_DIR) -> None:
    name = name or active_set_name(sets_dir)
    clean = {"rooms": cfg.get("rooms", {})}
    rooms_file(name, sets_dir).write_text(json.dumps(clean, indent=2, ensure_ascii=False) + "\n")


def load_events_raw(name: str, sets_dir: Path = SETS_DIR) -> dict:
    path = set_dir(name, sets_dir) / "events.json"
    if not path.is_file():
        return {}
    value = json.loads(path.read_text())
    if not isinstance(value, dict) or not isinstance(value.get("events"), dict):
        raise ValueError(f"{path} must contain an 'events' object")
    return value["events"]


def save_events(events: dict, name: str | None = None, sets_dir: Path = SETS_DIR) -> None:
    name = name or active_set_name(sets_dir)
    (set_dir(name, sets_dir) / "events.json").write_text(
        json.dumps({"events": events}, indent=2, ensure_ascii=False) + "\n")


def normalize_entry(entry) -> dict:
    """Normalize compact output fields while retaining trigger metadata."""
    if not isinstance(entry, dict):
        entry = {}
    def choices(key):
        value = entry.get(key, [])
        return [item for item in value if isinstance(item, str) and item.strip()] \
            if isinstance(value, list) else []

    result = {
        "audio": choices("audio"),
        "tts": choices("tts"),
        "ai": choices("ai"),
    }
    for key in ("enabled", "thresholds", "minimum_confidence", "minimum_interval_minutes",
                "maximum_interval_minutes", "max_per_job", "remember_events", "memory_days",
                "proximity_radius", "default", "by_type"):
        if key in entry:
            result[key] = entry[key]
    return result


def _resolve_entry(event: str, entry, *, set_name: str, cfg: dict,
                   context: dict | None = None, sets_dir: Path = SETS_DIR,
                   excluded_audio: set[str] | None = None,
                   audio_selector=None, pool_key=None) -> dict:
    entry = normalize_entry(entry)
    context = context or {}
    tts_cfg = cfg.get("speech") or dict(DEFAULT_TTS)
    ai_cfg = cfg.get("text_generation") or {"engine": "none"}
    base = {"event": event, "set": set_name, "context": context,
            "tts": tts_cfg, "ai": ai_cfg}
    if entry.get("enabled") is False:
        return {**base, "kind": "none", "disabled": True, "fallbacks": [],
                "reason": "event disabled"}
    candidates = []
    clips_dir = set_dir(set_name, sets_dir) / "clips"
    audio = [clip for clip in entry["audio"]
             if isinstance(clip, str) and clip.endswith(".wav") and "/" not in clip
             and "\\" not in clip and ".." not in clip and (clips_dir / clip).is_file()
             and clip not in (excluded_audio or set())]
    tts_enabled = tts_cfg.get("engine") not in (None, "none")
    ai_enabled = ai_cfg.get("engine") not in (None, "none") and tts_enabled
    if entry["ai"] and ai_enabled:
        candidates.append({**base, "kind": "ai", "ai_prompt": random.choice(entry["ai"])})
    if entry["tts"] and tts_enabled:
        text = random.choice(entry["tts"])
        if event == "maintenance_status":
            text = text.format_map(defaultdict(str, context))
        candidates.append({**base, "kind": "text", "text": text})
    if audio:
        selected = (audio_selector((set_name, pool_key or event), audio)
                    if audio_selector else random.choice(audio))
        candidates.append({**base, "kind": "audio", "file": selected})
    if not candidates and ai_enabled and ai_cfg.get("prompt_template"):
        candidates.append({**base, "kind": "ai",
                           "ai_prompt": ai_cfg["prompt_template"]})
    if candidates:
        return {**candidates[0], "fallbacks": candidates[1:]}
    return {**base, "kind": "none", "fallbacks": [],
            "reason": "configure a matching AI/TTS provider" if entry["ai"] or entry["tts"]
            else "no output configured"}


def resolve_event_announcement(event: str, name: str | None = None, context: dict | None = None,
                               sets_dir: Path = SETS_DIR, alt_keys: list | None = None,
                               excluded_audio: set[str] | None = None,
                               audio_selector=None) -> dict:
    name = name or active_set_name(sets_dir)
    cfg = load_settings(name, sets_dir)
    events = load_events_raw(name, sets_dir)
    if event == "obstacle_detected":
        obstacle = events.get(event, {})
        if isinstance(obstacle, dict) and obstacle.get("enabled") is not True:
            return _resolve_entry(event, obstacle, set_name=name, cfg=cfg,
                                  context=context, sets_dir=sets_dir,
                                  excluded_audio=excluded_audio, audio_selector=audio_selector)
        if isinstance(obstacle, dict) and ("default" in obstacle or "by_type" in obstacle):
            variants = obstacle.get("by_type", {})
            for key in alt_keys or []:
                candidate = variants.get(key) if isinstance(variants, dict) else None
                if isinstance(candidate, dict):
                    resolved = _resolve_entry(event, candidate, set_name=name, cfg=cfg,
                                              context=context, sets_dir=sets_dir,
                                              excluded_audio=excluded_audio, audio_selector=audio_selector,
                                              pool_key=(event, key))
                    if resolved["kind"] != "none":
                        return {**resolved, "obstacle_type": key}
            return _resolve_entry(event, obstacle.get("default", {}), set_name=name,
                                  cfg=cfg, context=context, sets_dir=sets_dir,
                                  excluded_audio=excluded_audio, audio_selector=audio_selector,
                                  pool_key=(event, "default"))
    for key in [*(alt_keys or []), event]:
        if key in events:
            candidate_entry = events[key]
            resolved_event = key
            if (event == "maintenance_status" and key != event
                    and key.startswith("maintenance_status_")
                    and isinstance(candidate_entry, dict)):
                base_entry = normalize_entry(events.get(event, {}))
                alias_entry = normalize_entry(candidate_entry)
                candidate_entry = {**candidate_entry,
                                   "tts": [*base_entry["tts"], *alias_entry["tts"]],
                                   "ai": [*base_entry["ai"], *alias_entry["ai"]]}
                resolved_event = event
            resolved = _resolve_entry(resolved_event, candidate_entry, set_name=name, cfg=cfg,
                                      context=context, sets_dir=sets_dir,
                                      excluded_audio=excluded_audio, audio_selector=audio_selector,
                                      pool_key=(event, key))
            if resolved.get("disabled"):
                return resolved
            if resolved["kind"] != "none":
                return resolved
    return _resolve_entry(event, {}, set_name=name, cfg=cfg, context=context,
                          sets_dir=sets_dir, excluded_audio=excluded_audio,
                          audio_selector=audio_selector)


def resolve_room_announcement(room_id: int, event: str, name: str | None = None,
                              sets_dir: Path = SETS_DIR, context: dict | None = None,
                              excluded_audio: set[str] | None = None,
                              audio_selector=None) -> dict:
    name = name or active_set_name(sets_dir)
    settings = load_settings(name, sets_dir)
    cfg = load_rooms(name, sets_dir)
    room = cfg.get("rooms", {}).get(str(room_id), {})
    room_name = room.get("name") or f"room {room_id}"
    context = {**(context or {}), "room_id": room_id, "room_name": room_name}
    entry = room.get("events", {}).get(event, {})
    if isinstance(entry, dict) and "ai" not in entry:
        global_entry = load_events_raw(name, sets_dir).get(event, {})
        if (isinstance(global_entry, dict) and "default" not in global_entry
                and "by_type" not in global_entry and isinstance(global_entry.get("ai"), list)):
            entry = {**entry, "ai": global_entry["ai"]}
    resolved = _resolve_entry(event, entry, set_name=name, cfg=settings,
                              context=context, sets_dir=sets_dir,
                              excluded_audio=excluded_audio, audio_selector=audio_selector,
                              pool_key=(event, "room", room_id))
    return {**resolved, "room_id": room_id, "room_name": room_name}


def room_id_by_name(room_name: str | None, name: str | None = None,
                    sets_dir: Path = SETS_DIR) -> int | None:
    """Find a configured room ID by its configured name, case-insensitively."""
    if not isinstance(room_name, str) or not room_name.strip():
        return None
    name = name or active_set_name(sets_dir)
    wanted = room_name.strip().casefold()
    for room_id, room in load_rooms(name, sets_dir).get("rooms", {}).items():
        if isinstance(room, dict) and isinstance(room.get("name"), str):
            if room["name"].strip().casefold() == wanted:
                try:
                    return int(room_id)
                except ValueError:
                    continue
    return None


def resolve_announcement(event: str, *, name: str | None = None, context: dict | None = None,
                         room_id: int | None = None, alt_keys: list | None = None,
                         excluded_audio: set[str] | None = None,
                         audio_selector=None, sets_dir: Path = SETS_DIR) -> dict:
    if event == "obstacle_detected":
        set_name = name or active_set_name(sets_dir)
        obstacle = load_events_raw(set_name, sets_dir).get(event, {})
        if not isinstance(obstacle, dict) or obstacle.get("enabled") is not True:
            return resolve_event_announcement(event, set_name, context,
                                              excluded_audio=excluded_audio,
                                              audio_selector=audio_selector,
                                              sets_dir=sets_dir)
    named_room_id = None
    if event in {"room_entered", "room_cleaned", "idle_monologue"}:
        named_room_id = room_id_by_name((context or {}).get("room_name"), name, sets_dir)
        if named_room_id is not None and named_room_id != room_id:
            resolved = resolve_room_announcement(named_room_id, event, name, sets_dir,
                                                 context=context,
                                                 excluded_audio=excluded_audio,
                                                 audio_selector=audio_selector)
            if resolved.get("disabled") or resolved["kind"] != "none":
                return resolved
    if room_id is not None:
        resolved = resolve_room_announcement(room_id, event, name, sets_dir, context=context,
                                             excluded_audio=excluded_audio,
                                             audio_selector=audio_selector)
        if resolved.get("disabled"):
            return resolved
        if resolved["kind"] != "none":
            return resolved
    return resolve_event_announcement(event, name, context, alt_keys=alt_keys,
                                      excluded_audio=excluded_audio,
                                      audio_selector=audio_selector,
                                      sets_dir=sets_dir)


def update_event(event: str, entry: dict, name: str | None = None,
                 sets_dir: Path = SETS_DIR) -> dict:
    name = name or active_set_name(sets_dir)
    events = load_events_raw(name, sets_dir)
    raw = events.get(event, {})
    nested_obstacles = (event == "obstacle_detected" and isinstance(raw, dict)
                        and ("default" in raw or "by_type" in raw))
    current = dict(raw) if nested_obstacles else normalize_entry(raw)
    if not nested_obstacles:
        for metadata in ("enabled", "thresholds", "minimum_confidence",
                         "minimum_interval_minutes", "maximum_interval_minutes", "max_per_job",
                         "remember_events", "memory_days", "proximity_radius"):
            if isinstance(raw, dict) and metadata in raw:
                current[metadata] = raw[metadata]
    for key in ("audio", "tts", "ai", "enabled", "thresholds",
                "minimum_confidence", "minimum_interval_minutes", "maximum_interval_minutes",
                "max_per_job", "remember_events", "memory_days", "proximity_radius",
                "default", "by_type"):
        if key in entry:
            current[key] = entry[key]
    events[event] = current
    save_events(events, name, sets_dir)
    return current


def update_room(room_id: int, entry: dict, name: str | None = None,
                sets_dir: Path = SETS_DIR) -> dict:
    name = name or active_set_name(sets_dir)
    cfg = load_rooms(name, sets_dir)
    rooms = cfg.setdefault("rooms", {})
    current = rooms.get(str(room_id), {})
    for key in ("name", "events"):
        if key in entry:
            current[key] = entry[key]
    rooms[str(room_id)] = current
    save_rooms(cfg, name, sets_dir)
    return current
