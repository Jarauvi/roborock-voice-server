import json
import tempfile
import unittest
import wave
from pathlib import Path

from check_voice_set import check_voice_set


class VoiceSetCheckerTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.folder = self.root / "default"
        (self.folder / "clips").mkdir(parents=True)
        self.write("events.json", {"events": {"home": {"audio": ["home.wav"]}}})
        self.write("rooms.json", {"rooms": {"7": {"name": "Hall", "events": {}}}})
        with wave.open(str(self.folder / "clips" / "home.wav"), "wb") as clip:
            clip.setnchannels(1)
            clip.setsampwidth(2)
            clip.setframerate(16000)
            clip.writeframes(b"\0\0" * 1600)

    def tearDown(self):
        self.temp.cleanup()

    def write(self, name, value):
        (self.folder / name).write_text(json.dumps(value), encoding="utf-8")

    def test_valid_voice_set_has_no_errors(self):
        errors, warnings = check_voice_set("default", self.root)
        self.assertEqual(errors, [])
        self.assertEqual(warnings, [])

    def test_reports_missing_clip_and_duplicate_choices(self):
        self.write("events.json", {"events": {"home": {
            "audio": ["missing.wav", "missing.wav"]}}})
        errors, warnings = check_voice_set("default", self.root)
        self.assertTrue(any("missing clip" in item for item in errors))
        self.assertTrue(any("duplicate audio" in item for item in warnings))

    def test_reports_invalid_room_id_and_malformed_entry(self):
        self.write("rooms.json", {"rooms": {"kitchen": {"events": {
            "room_cleaned": {"audio": "oops"}}}}})
        errors, _ = check_voice_set("default", self.root)
        self.assertTrue(any("room ID" in item for item in errors))
        self.assertTrue(any("audio must be an array" in item for item in errors))

    def test_reports_malformed_json(self):
        (self.folder / "events.json").write_text("{")
        errors, _ = check_voice_set("default", self.root)
        self.assertTrue(any("events.json" in item for item in errors))

    def test_validates_maintenance_thresholds(self):
        self.write("events.json", {"events": {"maintenance_status": {
            "enabled": True, "thresholds": {"main_brush": [25, 25]}}}})
        errors, _ = check_voice_set("default", self.root)
        self.assertTrue(any("unique percentages" in item for item in errors))

