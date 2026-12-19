import json
import tempfile
import unittest
from pathlib import Path

import rooms


class OutputResolutionTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.voice_set = self.root / "default"
        (self.voice_set / "clips").mkdir(parents=True)
        (self.voice_set / "clips" / "sound.wav").write_bytes(b"wav")
        (self.root / "active.txt").write_text("default\n")
        self.settings = json.loads(json.dumps(rooms.DEFAULT_SETTINGS))
        self.settings["speech"] = {"engine": "piper-local", "voice": "model.onnx"}
        self.settings["text_generation"] = {
            **self.settings["text_generation"], "engine": "openai-compatible",
            "model": "chat-model", "url": "https://example.test/chat/completions",
        }
        self.write("settings.json", self.settings)
        self.events = {
            "events": {
                "charging_complete": {
                    "audio": ["sound.wav"],
                    "tts": ["The battery is full."],
                    "ai": ["Announce a full battery with a quip. Context: {context}"],
                }
            }
        }
        self.write("events.json", self.events)
        self.write("rooms.json", {"rooms": {}})

    def tearDown(self):
        self.temp.cleanup()

    def write(self, name, data):
        (self.voice_set / name).write_text(json.dumps(data))

    def test_fixed_fallback_order(self):
        resolved = rooms.resolve_event_announcement(
            "charging_complete", name="default", sets_dir=self.root)
        self.assertEqual(resolved["kind"], "ai")
        self.assertEqual([item["kind"] for item in resolved["fallbacks"]], ["text", "audio"])

    def test_tts_is_used_before_audio_when_ai_is_off(self):
        self.settings["text_generation"]["engine"] = "none"
        self.write("settings.json", self.settings)
        resolved = rooms.resolve_event_announcement(
            "charging_complete", name="default", sets_dir=self.root)
        self.assertEqual(resolved["kind"], "text")
        self.assertEqual(resolved["fallbacks"][0]["kind"], "audio")

    def test_room_prompt_inherits_global_event_prompt(self):
        self.write("rooms.json", {"rooms": {"7": {
            "name": "Kitchen",
            "events": {"charging_complete": {"audio": [], "tts": []}},
        }}})
        resolved = rooms.resolve_room_announcement(
            7, "charging_complete", name="default", sets_dir=self.root)
        self.assertEqual(resolved["kind"], "ai")
        self.assertEqual(resolved["context"]["room_name"], "Kitchen")

    def test_disabled_entry_is_not_resolved(self):
        self.events["events"]["charging_complete"]["enabled"] = False
        self.write("events.json", self.events)
        resolved = rooms.resolve_event_announcement(
            "charging_complete", name="default", sets_dir=self.root)
        self.assertEqual(resolved["kind"], "none")
        self.assertTrue(resolved["disabled"])


if __name__ == "__main__":
    unittest.main()
