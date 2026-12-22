"""Validate voice-set JSON definitions and referenced WAV files offline."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
import sys
import wave

import rooms
from runtime_paths import SETS_DIR


def _read_json(path, errors):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        errors.append(f"{path.name}: {exc}")
        return None


def _check_choices(label, entry, clips_dir, referenced, errors, warnings):
    if not isinstance(entry, dict):
        errors.append(f"{label}: entry must be an object")
        return
    if "enabled" in entry and not isinstance(entry["enabled"], bool):
        errors.append(f"{label}: enabled must be true or false")
    active = entry.get("enabled") is not False
    for field in ("audio", "tts", "ai"):
        values = entry.get(field, [])
        if not isinstance(values, list):
            errors.append(f"{label}: {field} must be an array")
            continue
        duplicates = [value for value, count in Counter(map(str, values)).items() if count > 1]
        if duplicates:
            warnings.append(f"{label}: duplicate {field} choices: {', '.join(duplicates)}")
        for index, value in enumerate(values):
            if not isinstance(value, str) or not value.strip():
                errors.append(f"{label}: {field}[{index}] must be a non-empty string")
                continue
            if field != "audio":
                continue
            if (Path(value).name != value or not value.lower().endswith(".wav")
                    or ".." in value):
                errors.append(f"{label}: unsafe or non-WAV audio filename {value!r}")
                continue
            referenced.add(value)
            path = clips_dir / value
            if not path.is_file():
                errors.append(f"{label}: missing clip {value}")
                continue
            try:
                with wave.open(str(path), "rb") as wav:
                    duration = wav.getnframes() / wav.getframerate()
                    if wav.getnframes() <= 0 or wav.getframerate() <= 0:
                        raise ValueError("empty or invalid WAV")
                    if duration > 10:
                        warnings.append(f"{label}: {value} is {duration:.1f}s; robot clips are limited to about 10s")
            except (wave.Error, OSError, ZeroDivisionError, ValueError) as exc:
                errors.append(f"{label}: invalid WAV {value}: {exc}")
    if active and not any(entry.get(key) for key in ("audio", "tts", "ai")):
        warnings.append(f"{label}: enabled entry has no output choices")


def check_voice_set(name, sets_dir=SETS_DIR, encode=False):
    """Return (errors, warnings) for one set. Never connects to a robot."""
    errors, warnings = [], []
    try:
        folder = rooms.set_dir(name, Path(sets_dir))
    except (FileNotFoundError, OSError) as exc:
        return [str(exc)], []
    events_path = folder / "events.json"
    events_doc = _read_json(events_path, errors)
    rooms_doc = _read_json(folder / "rooms.json", errors) if (folder / "rooms.json").exists() else {"rooms": {}}
    settings_doc = _read_json(folder / "settings.json", errors) if (folder / "settings.json").exists() else None
    events = {}
    if events_doc is not None:
        if not isinstance(events_doc, dict) or set(events_doc) != {"events"} or not isinstance(events_doc.get("events"), dict):
            errors.append("events.json: must contain only an events object")
        else:
            events = events_doc["events"]
    if rooms_doc is not None and (not isinstance(rooms_doc, dict) or set(rooms_doc) != {"rooms"}
                                  or not isinstance(rooms_doc.get("rooms"), dict)):
        errors.append("rooms.json: must contain only a rooms object")
    if settings_doc is not None:
        try:
            rooms.load_settings(name, Path(sets_dir))
        except (ValueError, json.JSONDecodeError, OSError) as exc:
            errors.append(f"settings.json: {exc}")

    referenced = set()
    clips_dir = folder / "clips"
    if isinstance(events, dict):
        for event, entry in events.items():
            if not isinstance(event, str) or not event:
                errors.append("events.json: event names must be non-empty strings")
                continue
            label = f"event {event}"
            if event == "obstacle_detected" and isinstance(entry, dict) and ("default" in entry or "by_type" in entry):
                if entry.get("enabled") is not True:
                    warnings.append(f"{label}: obstacle detection is disabled")
                if "default" in entry:
                    _check_choices(f"{label} default", entry["default"], clips_dir, referenced, errors, warnings)
                variants = entry.get("by_type", {})
                if not isinstance(variants, dict):
                    errors.append(f"{label}: by_type must be an object")
                else:
                    for kind, variant in variants.items():
                        _check_choices(f"{label} type {kind}", variant, clips_dir, referenced, errors, warnings)
            else:
                _check_choices(label, entry, clips_dir, referenced, errors, warnings)
            if event == "maintenance_status" and isinstance(entry, dict):
                thresholds = entry.get("thresholds", {})
                supported = {"main_brush", "side_brush", "filter", "sensors"}
                if not isinstance(thresholds, dict) or set(thresholds) - supported:
                    errors.append(f"{label}: thresholds must use main_brush, side_brush, filter, or sensors")
                else:
                    for component, values in thresholds.items():
                        if (not isinstance(values, list) or any(
                                isinstance(value, bool) or not isinstance(value, (int, float))
                                or not 0 <= value <= 100 for value in values)
                                or len(values) != len(set(values))):
                            errors.append(f"{label}: thresholds.{component} must be unique percentages from 0 to 100")
                    if entry.get("enabled") is True and not any(thresholds.values()):
                        errors.append(f"{label}: enabled maintenance event needs at least one threshold")

    room_map = rooms_doc.get("rooms", {}) if isinstance(rooms_doc, dict) else {}
    if isinstance(room_map, dict):
        for room_id, room in room_map.items():
            label = f"room {room_id}"
            if not isinstance(room_id, str) or not re.fullmatch(r"\d+", room_id):
                errors.append(f"{label}: room ID must be a numeric string")
            if not isinstance(room, dict):
                errors.append(f"{label}: definition must be an object")
                continue
            if "name" in room and (not isinstance(room["name"], str) or not room["name"].strip()):
                errors.append(f"{label}: name must be a non-empty string")
            room_events = room.get("events", {})
            if not isinstance(room_events, dict):
                errors.append(f"{label}: events must be an object")
                continue
            for event, entry in room_events.items():
                _check_choices(f"{label}, event {event}", entry, clips_dir, referenced, errors, warnings)

    present = {path.name for path in clips_dir.glob("*.wav")} if clips_dir.is_dir() else set()
    for unused in sorted(present - referenced):
        warnings.append(f"unreferenced clip: {unused}")
    if encode:
        from roborock_voice_server import encode_clip
        for filename in sorted(referenced & present):
            try:
                payload = encode_clip(clips_dir / filename)
                if len(payload) > 65536:
                    errors.append(f"{filename}: encoded payload exceeds 64 KiB")
            except Exception as exc:
                errors.append(f"{filename}: cannot encode for Roborock playback: {exc}")
    return errors, warnings


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("set", nargs="?", help="voice-set name (defaults to active set)")
    parser.add_argument("--sets-dir", type=Path, default=SETS_DIR)
    parser.add_argument("--encode", action="store_true", help="encode every referenced WAV locally")
    args = parser.parse_args(argv)
    try:
        name = args.set or rooms.active_set_name(args.sets_dir)
    except (FileNotFoundError, OSError) as exc:
        print(f"ERROR: {exc}")
        return 1
    errors, warnings = check_voice_set(name, args.sets_dir, args.encode)
    print(f"Voice set: {name}")
    for message in warnings:
        print(f"WARN: {message}")
    for message in errors:
        print(f"ERROR: {message}")
    if errors:
        print(f"Failed: {len(errors)} error(s), {len(warnings)} warning(s)")
        return 1
    print(f"OK: no errors, {len(warnings)} warning(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
