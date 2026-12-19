"""Voice-set configuration and mode-aware announcement resolution.

Each event or room can choose randomly among audio clips or prewritten TTS
texts, or generate text with AI and render it with a separate TTS engine.
"""
import json
import random
from pathlib import Path
import runtime_paths

SETS_DIR = runtime_paths.SETS_DIR
STRATEGIES = {"audio", "prewritten_tts", "ai_tts"}
DEFAULT_TTS = {
    "engine": "piper-local",
    "voice": str(runtime_paths.PIPER_DIR / "en_US-lessac-medium.onnx"),
}
DEFAULT_SETTINGS = {
    "speech": dict(DEFAULT_TTS),
    "text_generation": {"engine": "none"},
}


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
        return value
    return {"speech": dict(DEFAULT_TTS), "text_generation": {"engine": "none"}}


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
    """Apply output defaults to one event or room-event entry."""
    if not isinstance(entry, dict):
        entry = {}
    strategy = entry.get("strategy", ["audio", "prewritten_tts", "ai_tts"])
    if isinstance(strategy, str):
        strategy = [strategy]
    strategy = [s for s in strategy if s in STRATEGIES] if isinstance(strategy, list) else []
    return {"strategy": strategy, "audio": entry.get("audio", []) or [],
            "texts": entry.get("texts", []) or [], "ai": entry.get("ai"),
            "tts": entry.get("tts")}


def _tts_config(entry: dict, cfg: dict) -> dict:
    return entry.get("tts") or cfg.get("speech") or dict(DEFAULT_TTS)


def _ai_config(entry: dict, cfg: dict, event: str) -> dict:
    import ai_prompts

    shared = cfg.get("text_generation") or {"engine": "none"}
    override = entry.get("ai")
    result = {**shared, **(override if isinstance(override, dict) else {})}
    if not (isinstance(override, dict) and override.get("prompt_template")):
        event_prompt = ai_prompts.event_prompt(event)
        if event_prompt:
            result["prompt_template"] = event_prompt
    return result


def _resolve_entry(event: str, entry, *, set_name: str, cfg: dict,
                   context: dict | None = None, sets_dir: Path = SETS_DIR,
                   prompt_event: str | None = None) -> dict:
    entry = normalize_entry(entry)
    context = context or {}
    tts_cfg, ai_cfg = _tts_config(entry, cfg), _ai_config(entry, cfg, prompt_event or event)
    base = {"event": event, "set": set_name, "context": context,
            "tts": tts_cfg, "ai": ai_cfg, "strategy": entry["strategy"]}
    available = []
    clips_dir = set_dir(set_name, sets_dir) / "clips"
    audio = [clip for clip in entry["audio"]
             if isinstance(clip, str) and clip.endswith(".wav") and "/" not in clip
             and "\\" not in clip and ".." not in clip and (clips_dir / clip).is_file()]
    if audio:
        available.append("audio")
    if entry["texts"]:
        available.append("prewritten_tts")
    if ai_cfg.get("engine") not in (None, "none"):
        available.append("ai_tts")
    for mode in entry["strategy"]:
        if mode == "audio" and audio:
            return {**base, "kind": "audio", "file": random.choice(audio)}
        if (mode == "prewritten_tts" and entry["texts"]
                and tts_cfg.get("engine") not in (None, "none")):
            return {**base, "kind": "text", "text": random.choice(entry["texts"])}
        if (mode == "ai_tts" and ai_cfg.get("engine") not in (None, "none")
                and tts_cfg.get("engine") not in (None, "none")):
            return {**base, "kind": "ai"}
    return {**base, "kind": "none", "available_modes": available,
            "reason": "configure a TTS renderer for text-based strategies" if available else "no output configured"}


def resolve_event_announcement(event: str, name: str | None = None, context: dict | None = None,
                               sets_dir: Path = SETS_DIR, alt_keys: list | None = None) -> dict:
    name = name or active_set_name(sets_dir)
    cfg = load_settings(name, sets_dir)
    events = load_events_raw(name, sets_dir)
    if event == "obstacle_detected":
        obstacle = events.get(event, {})
        if isinstance(obstacle, dict) and ("default" in obstacle or "by_type" in obstacle):
            variants = obstacle.get("by_type", {})
            for key in alt_keys or []:
                candidate = variants.get(key) if isinstance(variants, dict) else None
                if isinstance(candidate, dict):
                    resolved = _resolve_entry(event, candidate, set_name=name, cfg=cfg,
                                              context=context, sets_dir=sets_dir,
                                              prompt_event=event)
                    if resolved["kind"] != "none":
                        return {**resolved, "obstacle_type": key}
            return _resolve_entry(event, obstacle.get("default", {}), set_name=name,
                                  cfg=cfg, context=context, sets_dir=sets_dir)
    for key in [*(alt_keys or []), event]:
        if key in events:
            resolved = _resolve_entry(key, events[key], set_name=name, cfg=cfg,
                                      context=context, sets_dir=sets_dir,
                                      prompt_event=event)
            if resolved["kind"] != "none":
                return resolved
    return _resolve_entry(event, {}, set_name=name, cfg=cfg, context=context, sets_dir=sets_dir)


def resolve_room_announcement(room_id: int, event: str, name: str | None = None,
                              sets_dir: Path = SETS_DIR, context: dict | None = None) -> dict:
    name = name or active_set_name(sets_dir)
    settings = load_settings(name, sets_dir)
    cfg = load_rooms(name, sets_dir)
    room = cfg.get("rooms", {}).get(str(room_id), {})
    room_name = room.get("name") or f"room {room_id}"
    context = {**(context or {}), "room_id": room_id, "room_name": room_name}
    entry = room.get("events", {}).get(event, {})
    resolved = _resolve_entry(event, entry, set_name=name, cfg=settings,
                              context=context, sets_dir=sets_dir)
    return {**resolved, "room_id": room_id, "room_name": room_name}


def resolve_announcement(event: str, *, name: str | None = None, context: dict | None = None,
                         room_id: int | None = None, alt_keys: list | None = None) -> dict:
    if room_id is not None:
        resolved = resolve_room_announcement(room_id, event, name, context=context)
        if resolved["kind"] != "none":
            return resolved
    return resolve_event_announcement(event, name, context, alt_keys=alt_keys)


def update_event(event: str, entry: dict, name: str | None = None,
                 sets_dir: Path = SETS_DIR) -> dict:
    name = name or active_set_name(sets_dir)
    events = load_events_raw(name, sets_dir)
    raw = events.get(event, {})
    nested_obstacles = (event == "obstacle_detected" and isinstance(raw, dict)
                        and ("default" in raw or "by_type" in raw))
    current = dict(raw) if nested_obstacles else normalize_entry(raw)
    if not nested_obstacles:
        for metadata in ("enabled", "thresholds", "minimum_confidence"):
            if isinstance(raw, dict) and metadata in raw:
                current[metadata] = raw[metadata]
    for key in ("strategy", "audio", "texts", "ai", "tts", "enabled", "thresholds",
                "minimum_confidence", "default", "by_type"):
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
