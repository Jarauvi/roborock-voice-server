"""Voice-set configuration and mode-aware announcement resolution.

Each event or room can choose randomly among audio clips or prewritten TTS
texts, or generate text with AI and render it with a separate TTS engine.
"""
import json
import random
from pathlib import Path

SETS_DIR = Path("/opt/kotikallio/data/roborock/voice-sets")
STRATEGIES = {"audio", "prewritten_tts", "ai_tts"}
DEFAULT_TTS = {
    "engine": "piper-local",
    "voice": "/opt/kotikallio/data/roborock/tts/voices/en_US-lessac-medium.onnx",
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


def load_rooms(name: str | None = None, sets_dir: Path = SETS_DIR) -> dict:
    name = name or active_set_name(sets_dir)
    f = rooms_file(name, sets_dir)
    if f.is_file():
        return json.loads(f.read_text())
    return {"default_tts": dict(DEFAULT_TTS), "default_ai": {"engine": "none"}, "rooms": {}}


def save_rooms(cfg: dict, name: str | None = None, sets_dir: Path = SETS_DIR) -> None:
    name = name or active_set_name(sets_dir)
    rooms_file(name, sets_dir).write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n")


def load_events_raw(name: str, sets_dir: Path = SETS_DIR) -> dict:
    path = set_dir(name, sets_dir) / "events.json"
    return json.loads(path.read_text()) if path.is_file() else {}


def save_events(events: dict, name: str | None = None, sets_dir: Path = SETS_DIR) -> None:
    name = name or active_set_name(sets_dir)
    (set_dir(name, sets_dir) / "events.json").write_text(
        json.dumps(events, indent=2, ensure_ascii=False) + "\n")


def normalize_entry(entry) -> dict:
    """Normalize legacy audio lists and current entries to the shared schema."""
    if isinstance(entry, list):
        entry = {"audio": entry}
    if not isinstance(entry, dict):
        entry = {}
    strategy = entry.get("strategy", ["audio", "prewritten_tts", "ai_tts"])
    if isinstance(strategy, str):
        strategy = [strategy]
    strategy = [s for s in strategy if s in STRATEGIES] if isinstance(strategy, list) else []
    legacy_tts = entry.get("tts") if isinstance(entry.get("tts"), dict) else None
    ai = entry.get("ai")
    tts_cfg = legacy_tts
    # Older configs used tts.engine=ai for both generation and rendering.
    if legacy_tts and legacy_tts.get("engine") == "ai":
        ai = ai or legacy_tts
        tts_cfg = {**legacy_tts, "engine": legacy_tts.get("render_engine", "piper-local")}
    return {"strategy": strategy, "audio": entry.get("audio", []) or [],
            "texts": entry.get("texts", []) or [], "ai": ai, "tts": tts_cfg}


# Kept for sync scripts from earlier voice-set revisions.
_normalize_entry = normalize_entry


def _tts_config(entry: dict, cfg: dict) -> dict:
    return entry.get("tts") or cfg.get("default_tts") or dict(DEFAULT_TTS)


def _ai_config(entry: dict, cfg: dict) -> dict:
    return entry.get("ai") or cfg.get("default_ai") or {"engine": "none"}


def _resolve_entry(event: str, entry, *, set_name: str, cfg: dict,
                   context: dict | None = None, sets_dir: Path = SETS_DIR) -> dict:
    entry = normalize_entry(entry)
    context = context or {}
    tts_cfg, ai_cfg = _tts_config(entry, cfg), _ai_config(entry, cfg)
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
    cfg = load_rooms(name, sets_dir)
    events = load_events_raw(name, sets_dir)
    for key in [*(alt_keys or []), event]:
        if key in events:
            resolved = _resolve_entry(key, events[key], set_name=name, cfg=cfg,
                                      context=context, sets_dir=sets_dir)
            if resolved["kind"] != "none":
                return resolved
    return _resolve_entry(event, {}, set_name=name, cfg=cfg, context=context, sets_dir=sets_dir)


def resolve_room_announcement(room_id: int, event: str, name: str | None = None,
                              sets_dir: Path = SETS_DIR, context: dict | None = None) -> dict:
    name = name or active_set_name(sets_dir)
    cfg = load_rooms(name, sets_dir)
    room = cfg.get("rooms", {}).get(str(room_id), {})
    room_name = room.get("name") or f"huone {room_id}"
    context = {**(context or {}), "room_id": room_id, "room_name": room_name}
    entry = room.get("events", {}).get(event, room)
    resolved = _resolve_entry(event, entry, set_name=name, cfg=cfg,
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
    current = normalize_entry(events.get(event, []))
    for key in ("strategy", "audio", "texts", "ai", "tts"):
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
    for key in ("name", "strategy", "audio", "texts", "ai", "tts", "events"):
        if key in entry:
            current[key] = entry[key]
    rooms[str(room_id)] = current
    save_rooms(cfg, name, sets_dir)
    return current
