"""Sync audio.csv into the voice-set files.

Row key -> destination:
  <event>.wav -> clips.json metadata and events.json event audio/TTS sources
  obstacle_detected[_N] -> events.json events.obstacle_detected.default.tts
  obstacle_detected_<type>[_N] -> events.obstacle_detected.by_type[<type>].tts
  room_entered[_N] -> events.json events.room_entered.tts
  room_<id>[_N] -> rooms.json rooms[<id>].events.room_entered.tts
"""
import csv
import json
import re
from pathlib import Path

import rooms

CSV = Path(__file__).resolve().parent / "audio.csv"


def sync(set_name: str | None = None) -> dict:
    set_name = set_name or rooms.active_set_name()
    events = rooms.load_events_raw(set_name)
    cfg_rooms = rooms.load_rooms(set_name)
    clips_meta_path = rooms.set_dir(set_name) / "clips.json"
    clips_meta = json.loads(clips_meta_path.read_text()) if clips_meta_path.is_file() else {}
    summary = {"clip_transcriptions": 0, "audio_mappings": 0, "obstacle_tts": 0,
               "room_tts": 0, "room_entered_tts": 0, "room_cleaned_tts": 0,
               "idle_monologue_tts": 0, "room_idle_monologue_tts": 0}

    def output_entry(mapping, key):
        return mapping.setdefault(key, {"audio": [], "tts": [], "ai": []})

    def obstacle_output(kind):
        obstacle = events.setdefault("obstacle_detected", {
            "minimum_confidence": 0,
            "default": output_entry({}, "default"),
            "by_type": {},
        })
        obstacle.setdefault("default", output_entry({}, "default"))
        obstacle.setdefault("by_type", {})
        if kind == "default":
            return output_entry({"default": obstacle["default"]}, "default")
        return output_entry(obstacle["by_type"], kind)

    def obstacle_kind(key):
        if key == "obstacle_detected" or re.fullmatch(r"obstacle_detected_\d+", key):
            return "default"
        match = re.fullmatch(r"obstacle_detected_type_(\d+)(?:_\d+)?", key)
        if match:
            return f"type_{match.group(1)}"
        match = re.fullmatch(r"obstacle_detected_(.+?)(?:_\d+)?", key)
        return match.group(1) if match else None

    with CSV.open(newline="", encoding="utf-8") as source:
        rows = list(csv.reader(source))
    for row in rows:
        if not row or len(row) < 2:
            continue
        key, text = row[0].strip(), row[1].strip()
        if not text:
            continue
        base = re.sub(r"_\d+$", "", key)
        if key.endswith(".wav"):
            clips_meta.setdefault(key, {})["text"] = text
            clips_meta[key]["event"] = re.sub(r"_\d+$", "", key[:-4])
            event = clips_meta[key]["event"]
            if event == "obstacle_detected":
                entry = obstacle_output("default")
            else:
                entry = output_entry(events, event)
            clip_path = rooms.set_dir(set_name) / "clips" / key
            if clip_path.is_file():
                if key not in entry["audio"]:
                    entry["audio"].append(key)
                summary["audio_mappings"] += 1
            if text not in entry["tts"]:
                entry["tts"].append(text)
            summary["clip_transcriptions"] += 1
        elif (kind := obstacle_kind(key)) is not None:
            entry = obstacle_output(kind)
            if text not in entry["tts"]:
                entry["tts"].append(text)
            summary["obstacle_tts"] += 1
        elif base in {"room_entered", "room_cleaned"}:
            entry = output_entry(events, base)
            if text not in entry["tts"]:
                entry["tts"].append(text)
            summary[f"{base}_tts"] += 1
        elif (m := re.fullmatch(r"room_(\d+)_idle_monologue(?:_\d+)?", key)):
            room_id = m.group(1)
            room = cfg_rooms.setdefault("rooms", {}).setdefault(room_id, {})
            entry = output_entry(room.setdefault("events", {}), "idle_monologue")
            if text not in entry["tts"]:
                entry["tts"].append(text)
            summary["room_idle_monologue_tts"] += 1
        elif base == "idle_monologue":
            entry = output_entry(events, base)
            if text not in entry["tts"]:
                entry["tts"].append(text)
            summary["idle_monologue_tts"] += 1
        elif (m := re.match(r"room_(\d+)(_\d+)?$", key)):
            room_id = m.group(1)
            room = cfg_rooms.setdefault("rooms", {}).setdefault(room_id, {})
            room_event = output_entry(room.setdefault("events", {}), "room_entered")
            variants = room_event["tts"]
            if text not in variants:
                variants.append(text)
            summary["room_tts"] += 1
    rooms.save_events(events, set_name)
    rooms.save_rooms(cfg_rooms, set_name)
    clips_meta_path.write_text(json.dumps(clips_meta, indent=2, ensure_ascii=False) + "\n")
    return summary


if __name__ == "__main__":
    import sys
    print(sync(sys.argv[1] if len(sys.argv) > 1 else None))
