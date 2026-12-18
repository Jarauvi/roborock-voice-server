"""Sync audio_fi.csv into the voice-set files.

Row key -> destination:
  <name>.wav        -> clips.json transcription (+ events.json audio list)
  obstacle_detected[_N] -> events.json["obstacle_detected"].texts
  room_entered[_N]     -> events.json["room_entered"].texts
  room_<id>[_N]        -> rooms.json["rooms"]["<id>"].texts
"""
import csv
import json
import re
from pathlib import Path

import rooms

CSV = Path(__file__).resolve().parent / "audio_fi.csv"


def sync(set_name: str | None = None) -> dict:
    set_name = set_name or rooms.active_set_name()
    events = rooms.load_events_raw(set_name)
    cfg_rooms = rooms.load_rooms(set_name)
    clips_meta_path = rooms.set_dir_static(set_name) / "clips.json"
    clips_meta = json.loads(clips_meta_path.read_text()) if clips_meta_path.is_file() else {}
    summary = {"clips": 0, "obstacle_texts": 0, "room_texts": 0, "room_entered_texts": 0}
    for row in csv.reader(open(CSV)):
        if not row or len(row) < 2:
            continue
        key, text = row[0].strip(), row[1].strip()
        if not text:
            continue
        base = re.sub(r"_\d+$", "", key)
        if key.endswith(".wav"):
            clips_meta.setdefault(key, {})["text"] = text
            clips_meta[key]["event"] = re.sub(r"_\d+$", "", key[:-4])
            summary["clips"] += 1
        elif base == "obstacle_detected" or base.startswith("obstacle_detected_"):
            entry = rooms._normalize_entry(events.get(base, []))
            if text not in entry["texts"]:
                entry["texts"].append(text)
            events[base] = entry
            summary["obstacle_texts"] += 1
        elif base == "room_entered":
            entry = rooms._normalize_entry(events.get("room_entered", []))
            if text not in entry["texts"]:
                entry["texts"].append(text)
            events["room_entered"] = entry
            summary["room_entered_texts"] += 1
        elif (m := re.match(r"room_(\d+)(_\d+)?$", key)):
            room_id = m.group(1)
            room = cfg_rooms.setdefault("rooms", {}).setdefault(room_id, {})
            texts = room.setdefault("texts", [])
            if text not in texts:
                texts.append(text)
            summary["room_texts"] += 1
    rooms.save_events(events, set_name)
    rooms.save_rooms(cfg_rooms, set_name)
    clips_meta_path.write_text(json.dumps(clips_meta, indent=2, ensure_ascii=False) + "\n")
    return summary


if __name__ == "__main__":
    import sys
    print(sync(sys.argv[1] if len(sys.argv) > 1 else None))
