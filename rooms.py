"""Unified per-voice-set room map: one rooms.json per set.

Each room entry carries everything needed to voice an event in that room:
  name   — display name (seeded from the robot's map)
  audio  — list of pre-recorded clips (one is picked at random)
  texts  — list of prewritten TTS texts (one is picked at random)
  tts    — optional per-room override: {"engine": "piper-local"|"online"|"ai",
                                        ...engine-specific config}
Resolution order for an announcement: audio clips first, then texts rendered
through the configured TTS engine (room override, else set-level default_tts).
"""
import json
from pathlib import Path

SETS_DIR = Path("/opt/kotikallio/data/roborock/voice-sets")
ACTIVE_FILE = SETS_DIR / "active.txt"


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


def rooms_file(name: str, sets_dir: Path = SETS_DIR) -> Path:
    path = (sets_dir / name / "rooms.json").resolve()
    if sets_dir.resolve() not in path.parents:
        raise FileNotFoundError(f"unknown voice set {name!r}")
    return path


def load_rooms(name: str | None = None, sets_dir: Path = SETS_DIR) -> dict:
    name = name or active_set_name(sets_dir)
    f = rooms_file(name, sets_dir)
    if f.is_file():
        return json.loads(f.read_text())
    return {"default_tts": {"engine": "none"}, "rooms": {}}


def save_rooms(cfg: dict, name: str | None = None, sets_dir: Path = SETS_DIR) -> None:
    name = name or active_set_name(sets_dir)
    rooms_file(name, sets_dir).write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n")


def update_room(room_id: int, entry: dict, name: str | None = None, sets_dir: Path = SETS_DIR) -> dict:
    cfg = load_rooms(name, sets_dir)
    rooms = cfg.setdefault("rooms", {})
    cur = rooms.get(str(room_id), {})
    for key in ("name", "audio", "texts", "tts"):
        if key in entry:
            cur[key] = entry[key]
    rooms[str(room_id)] = cur
    save_rooms(cfg, name, sets_dir)
    return cur


def _normalize_entry(entry):
    """Accept legacy list-of-files or the unified {audio, texts, tts} object."""
    if isinstance(entry, list):
        return {"audio": entry, "texts": [], "tts": None}
    return {"audio": entry.get("audio", []), "texts": entry.get("texts", []),
            "tts": entry.get("tts")}


def resolve_event_announcement(event: str, name: str | None = None, context: dict | None = None,
                                sets_dir: Path = SETS_DIR, alt_keys: list | None = None) -> dict:
    """Unified resolver for any event: audio clip -> prewritten text -> TTS/AI.
    alt_keys: fallback event keys tried in order (e.g. obstacle type variants)."""
    import random
    name = name or active_set_name(sets_dir)
    cfg = load_rooms(name, sets_dir)
    events = load_events_raw(name, sets_dir)
    entry = None
    for key in [*(alt_keys or []), event]:
        if key in events:
            event, entry = key, _normalize_entry(events[key])
            break
    if entry is None:
        entry = _normalize_entry([])
    tts_cfg = entry["tts"] or cfg.get("default_tts") or {"engine": "none"}
    base = {"event": event, "set": name, "tts": tts_cfg, "context": context or {}}
    if entry["audio"]:
        return {**base, "kind": "audio", "file": random.choice(entry["audio"])}
    if entry["texts"]:
        return {**base, "kind": "text", "text": random.choice(entry["texts"])}
    if tts_cfg.get("engine") == "ai":
        return {**base, "kind": "ai", "prompt_context": {"event": event, **(context or {})}}
    return {**base, "kind": "none"}


def load_events_raw(name: str, sets_dir: Path = SETS_DIR) -> dict:
    f = set_dir_static(name, sets_dir) / "events.json"
    if f.is_file():
        return json.loads(f.read_text())
    return {}


def set_dir_static(name: str, sets_dir: Path = SETS_DIR) -> Path:
    path = (sets_dir / name).resolve()
    if sets_dir.resolve() not in path.parents:
        raise FileNotFoundError(f"unknown voice set {name!r}")
    return path


def save_events(events: dict, name: str | None = None, sets_dir: Path = SETS_DIR) -> None:
    name = name or active_set_name(sets_dir)
    (set_dir_static(name, sets_dir) / "events.json").write_text(
        json.dumps(events, indent=2, ensure_ascii=False) + "\n")


def update_event(event: str, entry: dict, name: str | None = None, sets_dir: Path = SETS_DIR) -> dict:
    name = name or active_set_name(sets_dir)
    events = load_events_raw(name, sets_dir)
    cur = _normalize_entry(events.get(event, []))
    for key in ("audio", "texts", "tts"):
        if key in entry:
            cur[key] = entry[key]
    events[event] = cur
    save_events(events, name, sets_dir)
    return cur


def resolve_room_announcement(room_id: int, event: str, name: str | None = None,
                              sets_dir: Path = SETS_DIR) -> dict:
    """Decide what to say for a room event: {'kind': 'audio'|'text', ...}."""
    cfg = load_rooms(name, sets_dir)
    room = cfg.get("rooms", {}).get(str(room_id), {})
    room_name = room.get("name") or f"huone {room_id}"
    audio = room.get("audio") or []
    if audio:
        import random
        return {"kind": "audio", "file": random.choice(audio), "room_id": room_id,
                "room_name": room_name, "event": event}
    texts = room.get("texts") or []
    if texts:
        import random
        tts = room.get("tts") or cfg.get("default_tts") or {"engine": "none"}
        return {"kind": "text", "text": random.choice(texts), "tts": tts, "room_id": room_id,
                "room_name": room_name, "event": event}
    return {"kind": "none", "room_id": room_id, "room_name": room_name, "event": event}
