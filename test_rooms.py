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

    def test_idle_monologue_can_use_room_specific_prompt(self):
        self.write("events.json", {"events": {"idle_monologue": {
            "tts": ["A quiet moment."], "ai": ["Global idle prompt."],
        }}})
        self.write("rooms.json", {"rooms": {"7": {
            "name": "Kitchen", "events": {"idle_monologue": {
                "tts": ["The kitchen is suspiciously quiet."],
                "ai": ["Offer a short thought about {room_name}. Context: {context}"],
            }},
        }}})
        resolved = rooms.resolve_room_announcement(
            7, "idle_monologue", name="default", sets_dir=self.root,
            context={"room_id": 7, "room_name": "Kitchen"})
        self.assertEqual(resolved["kind"], "ai")
        self.assertIn("{room_name}", resolved["ai_prompt"])
        self.assertEqual(resolved["context"]["room_name"], "Kitchen")

    def test_idle_audio_excludes_lines_already_used_this_job(self):
        (self.voice_set / "clips" / "idle_1.wav").write_bytes(b"wav")
        (self.voice_set / "clips" / "idle_2.wav").write_bytes(b"wav")
        self.write("events.json", {"events": {"idle_monologue": {
            "enabled": True, "audio": ["idle_1.wav", "idle_2.wav"],
            "tts": [], "ai": [],
        }}})
        resolved = rooms.resolve_event_announcement(
            "idle_monologue", name="default", sets_dir=self.root,
            excluded_audio={"idle_1.wav"})
        self.assertEqual(resolved["kind"], "audio")
        self.assertEqual(resolved["file"], "idle_2.wav")

    def test_audio_selector_receives_stable_event_pool_key(self):
        (self.voice_set / "clips" / "other.wav").write_bytes(b"wav")
        self.write("events.json", {"events": {"home": {
            "audio": ["sound.wav", "other.wav"]}}})
        calls = []

        def select(key, choices):
            calls.append((key, choices))
            return choices[-1]

        resolved = rooms.resolve_event_announcement(
            "home", name="default", sets_dir=self.root, audio_selector=select)
        self.assertEqual(resolved["file"], "other.wav")
        self.assertEqual(calls, [(('default', ('home', 'home')), ["sound.wav", "other.wav"])])

    def test_maintenance_tts_fills_component_context_fields(self):
        self.write("events.json", {"events": {"maintenance_status": {
            "tts": ["{component_name} is at {remaining_percent}% life."]}}})
        resolved = rooms.resolve_event_announcement(
            "maintenance_status", name="default", sets_dir=self.root,
            context={"component_name": "Main brush", "remaining_percent": 10})
        self.assertEqual(resolved["text"], "Main brush is at 10% life.")

    def test_maintenance_threshold_alias_uses_part_specific_audio(self):
        (self.voice_set / "clips" / "maintenance_status_filter_10pct.wav").write_bytes(b"wav")
        self.settings["speech"]["engine"] = "none"
        self.settings["text_generation"]["engine"] = "none"
        self.write("settings.json", self.settings)
        self.write("events.json", {"events": {
            "maintenance_status": {"enabled": True, "tts": ["Filter at {remaining_percent}%"]},
            "maintenance_status_filter_10pct": {
                "audio": ["maintenance_status_filter_10pct.wav"],
                "tts": ["The filter is nearly out of puff."]},
        }})
        resolved = rooms.resolve_event_announcement(
            "maintenance_status", name="default", sets_dir=self.root,
            alt_keys=["maintenance_status_filter_10pct"],
            context={"component": "filter", "component_name": "Filter",
                     "remaining_percent": 9, "threshold": 10})
        self.assertEqual(resolved["kind"], "audio")
        self.assertEqual(resolved["file"], "maintenance_status_filter_10pct.wav")

    def test_maintenance_alias_inherits_global_ai_prompt(self):
        self.write("events.json", {"events": {
            "maintenance_status": {"ai": ["Report {component_name} at {threshold}%"]},
            "maintenance_status_side_brush_25pct": {"audio": ["sound.wav"]},
        }})
        resolved = rooms.resolve_event_announcement(
            "maintenance_status", name="default", sets_dir=self.root,
            alt_keys=["maintenance_status_side_brush_25pct"],
            context={"component_name": "Side brush", "threshold": 25})
        self.assertEqual(resolved["kind"], "ai")
        self.assertEqual(resolved["ai_prompt"], "Report {component_name} at {threshold}%")

    def test_room_name_fallback_uses_room_override_when_map_id_differs(self):
        (self.voice_set / "clips" / "kitchen.wav").write_bytes(b"wav")
        self.write("events.json", {"events": {
            "room_entered": {"audio": ["sound.wav"]}}})
        self.write("rooms.json", {"rooms": {"22125": {
            "name": "Keittiö", "events": {"room_entered": {
                "audio": ["kitchen.wav"], "tts": [], "ai": []}}}}})
        resolved = rooms.resolve_announcement(
            "room_entered", name="default", sets_dir=self.root, room_id=3,
            context={"room_id": 3, "room_name": "KEITTIÖ"})
        self.assertEqual(resolved["kind"], "audio")
        self.assertEqual(resolved["file"], "kitchen.wav")
        self.assertEqual(resolved["room_id"], 22125)

    def test_disabled_entry_is_not_resolved(self):
        self.events["events"]["charging_complete"]["enabled"] = False
        self.write("events.json", self.events)
        resolved = rooms.resolve_event_announcement(
            "charging_complete", name="default", sets_dir=self.root)
        self.assertEqual(resolved["kind"], "none")
        self.assertTrue(resolved["disabled"])

    def test_set_selection_falls_back_to_first_available_set(self):
        (self.root / "active.txt").write_text("missing\n")
        self.assertEqual(rooms.active_set_name(self.root), "default")
        (self.root / "active.txt").write_text("default\n")
        self.assertEqual(rooms.active_set_name(self.root), "default")

    def test_set_paths_reject_unknown_and_path_escape(self):
        for name in ("absent", "../outside", str(self.root.parent / "outside")):
            with self.subTest(name=name), self.assertRaises(FileNotFoundError):
                rooms.set_dir(name, self.root)
        with self.assertRaises(FileNotFoundError):
            rooms.active_set_name(self.root / "empty")

    def test_available_sets_and_activation_only_change_active_pointer(self):
        private_set = self.root / "private"
        private_set.mkdir()
        (private_set / "events.json").write_text('{"events": {}}')
        self.assertEqual(rooms.available_sets(self.root), ["default", "private"])
        rooms.activate_set("private", self.root)
        self.assertEqual((self.root / "active.txt").read_text(), "private\n")
        self.assertEqual((private_set / "events.json").read_text(), '{"events": {}}')
        with self.assertRaises(FileNotFoundError):
            rooms.activate_set("missing", self.root)

    def test_settings_validation_and_default_merge(self):
        settings = rooms.load_settings("default", self.root)
        self.assertEqual(settings["speech"], self.settings["speech"] | {
            "engine": "piper-local", "voice": "model.onnx"})
        for value in ({"speech": {}, "text_generation": {}, "extra": {}},
                      {"speech": [], "text_generation": {}}):
            self.write("settings.json", value)
            with self.assertRaises(ValueError):
                rooms.load_settings("default", self.root)

    def test_room_and_event_json_validation(self):
        self.write("rooms.json", {"unexpected": {}})
        with self.assertRaises(ValueError):
            rooms.load_rooms("default", self.root)
        self.write("events.json", {"events": []})
        with self.assertRaises(ValueError):
            rooms.load_events_raw("default", self.root)

    def test_save_and_update_round_trip(self):
        rooms.save_settings(self.settings, "default", self.root)
        rooms.save_rooms({"rooms": {"7": {"name": "Kitchen"}}, "ignored": True},
                         "default", self.root)
        self.assertEqual(rooms.load_rooms("default", self.root),
                         {"rooms": {"7": {"name": "Kitchen"}}})
        result = rooms.update_event("battery_low", {"thresholds": [20], "tts": ["Low!"]},
                                    "default", self.root)
        self.assertEqual(result["thresholds"], [20])
        room = rooms.update_room(7, {"name": "Kitchenette", "events": {
            "room_entered": {"tts": ["Here!"]}}}, "default", self.root)
        self.assertEqual(room["name"], "Kitchenette")

    def test_obstacle_type_resolution_falls_back_to_default(self):
        self.events = {"events": {"obstacle_detected": {
            "enabled": True,
            "default": {"tts": ["I found something."]},
            "by_type": {"type_1": {"tts": ["Cable alert."]}},
        }}}
        self.write("events.json", self.events)
        typed = rooms.resolve_event_announcement(
            "obstacle_detected", "default", {"type": 1}, self.root, ["type_1"])
        fallback = rooms.resolve_event_announcement(
            "obstacle_detected", "default", {"type": 2}, self.root, ["type_2"])
        self.assertEqual(typed["text"], "Cable alert.")
        self.assertEqual(typed["obstacle_type"], "type_1")
        self.assertEqual(fallback["text"], "I found something.")

    def test_room_local_audio_wins_over_global_and_global_ai_is_inherited(self):
        self.write("events.json", {"events": {"room_entered": {
            "ai": ["Say hello"], "tts": ["Global greeting"]}}})
        self.write("rooms.json", {"rooms": {"7": {"name": "Kitchen", "events": {
            "room_entered": {"tts": ["Welcome to the kitchen"]}}}}})
        resolved = rooms.resolve_room_announcement(7, "room_entered", name="default",
                                                    sets_dir=self.root)
        self.assertEqual(resolved["kind"], "ai")
        self.assertEqual(resolved["context"]["room_name"], "Kitchen")
        self.assertEqual(resolved["fallbacks"][0]["text"], "Welcome to the kitchen")

    def test_missing_clip_is_filtered_and_prompt_template_can_be_fallback(self):
        self.events = {"events": {"pause": {
            "audio": ["missing.wav", "../escape.wav"], "ai": []}}}
        self.settings["text_generation"]["prompt_template"] = "Announce {event}."
        self.write("events.json", self.events)
        self.write("settings.json", self.settings)
        resolved = rooms.resolve_event_announcement("pause", "default", sets_dir=self.root)
        self.assertEqual(resolved["kind"], "ai")
        self.assertEqual(resolved["ai_prompt"], "Announce {event}.")


if __name__ == "__main__":
    unittest.main()
