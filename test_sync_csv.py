import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import sync_csv


class AudioCsvSyncTest(unittest.TestCase):
    def test_idle_monologue_rows_are_added_as_tts_choices(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            voice_set = root / "default"
            voice_set.mkdir()
            csv_path = root / "audio.csv"
            csv_path.write_text(
                'idle_monologue,"A quiet thought."\n'
                'idle_monologue_2,"Another quiet thought."\n', encoding="utf-8")
            events = {"idle_monologue": {
                "enabled": False, "audio": [], "tts": ["Existing line."], "ai": [],
            }}
            with (patch.object(sync_csv, "CSV", csv_path),
                  patch.object(sync_csv.rooms, "load_events_raw", return_value=events),
                  patch.object(sync_csv.rooms, "load_rooms", return_value={"rooms": {}}),
                  patch.object(sync_csv.rooms, "set_dir", return_value=voice_set),
                  patch.object(sync_csv.rooms, "save_events") as save_events,
                  patch.object(sync_csv.rooms, "save_rooms")):
                summary = sync_csv.sync("default")

            synced = save_events.call_args.args[0]
            self.assertEqual(synced["idle_monologue"]["tts"], [
                "Existing line.", "A quiet thought.", "Another quiet thought.",
            ])
            self.assertEqual(summary["idle_monologue_tts"], 2)
            self.assertFalse(synced["idle_monologue"]["enabled"])

    def test_room_idle_rows_are_added_to_matching_room_events(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            voice_set = root / "default"
            voice_set.mkdir()
            csv_path = root / "audio.csv"
            csv_path.write_text(
                'room_22125_idle_monologue,"Kitchen thought."\n', encoding="utf-8")
            events = {}
            cfg_rooms = {"rooms": {"22125": {"name": "Example kitchen", "events": {}}}}
            with (patch.object(sync_csv, "CSV", csv_path),
                  patch.object(sync_csv.rooms, "load_events_raw", return_value=events),
                  patch.object(sync_csv.rooms, "load_rooms", return_value=cfg_rooms),
                  patch.object(sync_csv.rooms, "set_dir", return_value=voice_set),
                  patch.object(sync_csv.rooms, "save_events"),
                  patch.object(sync_csv.rooms, "save_rooms") as save_rooms):
                summary = sync_csv.sync("default")

            synced = save_rooms.call_args.args[0]
            self.assertEqual(synced["rooms"]["22125"]["events"]["idle_monologue"]["tts"],
                             ["Kitchen thought."])
            self.assertEqual(summary["room_idle_monologue_tts"], 1)


if __name__ == "__main__":
    unittest.main()
