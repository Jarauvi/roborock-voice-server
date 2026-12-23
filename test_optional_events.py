import json
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from roborock.data.v1.v1_code_mappings import RoborockStateCode as State

import optional_events


class OptionalStatusEventsTest(unittest.TestCase):
    def setUp(self):
        self.detector = optional_events.OptionalStatusEvents()

    def test_features_are_disabled_without_options(self):
        old = {"state": State.cleaning, "battery": 50, "clean_time": 60,
               "clean_area": 100, "fan_power": 1, "dnd_enabled": 0}
        new = {**old, "battery": 10, "clean_time": 900, "clean_area": 2_000_000,
               "fan_power": 2}
        self.assertEqual(self.detector.select(old, new), [])
        self.assertFalse(self.detector.enabled("maintenance_status", {}))
        self.assertTrue(self.detector.enabled("maintenance_status", {
            "maintenance": {"enabled": True}}))

    def test_battery_edge_rearms_after_recharge(self):
        options = {"battery_below": [20]}
        base = {"state": State.cleaning, "dnd_enabled": 0}
        self.assertEqual(self.detector.select({**base, "battery": 21},
                                              {**base, "battery": 19}, options),
                         [("battery_low", {"battery": 19, "threshold": 20.0})])
        self.assertEqual(self.detector.select({**base, "battery": 19},
                                              {**base, "battery": 18}, options), [])
        self.detector.select({**base, "battery": 30}, {**base, "battery": 26}, options)
        self.assertEqual(self.detector.select({**base, "battery": 26},
                                              {**base, "battery": 19}, options)[0][0],
                         "battery_low")

    def test_charging_and_fan_edges(self):
        options = {"charging_complete": True, "fan_power_changed": True}
        self.assertEqual(self.detector.select(
            {"state": State.charging, "dnd_enabled": 0},
            {"state": State.charging_complete, "dnd_enabled": 0, "battery": 100}, options),
            [("charging_complete", {"battery": 100})])
        self.assertEqual(self.detector.select(
            {"state": State.cleaning, "dnd_enabled": 0, "fan_power": 1},
            {"state": State.cleaning, "dnd_enabled": 0, "fan_power": 2}, options),
            [("cleaning_power_changed", {"previous_fan_power": 1, "fan_power": 2})])

    def test_quiet_hours_clear_event_detection(self):
        result = self.detector.select(
            {"state": State.cleaning, "battery": 30, "dnd_enabled": 0},
            {"state": State.cleaning, "battery": 10, "dnd_enabled": 1},
            {"battery_below": [20]})
        self.assertEqual(result, [])


class OptionalEventConfigTest(unittest.TestCase):
    def test_load_config_maps_enabled_events_and_idle_policy(self):
        events = {
            "battery_low": {"enabled": True, "thresholds": [20, 10]},
            "docked": {"enabled": True},
            "charging_complete": {"enabled": True},
            "cleaning_milestone": {"enabled": True, "thresholds": {
                "minutes": [30], "area_m2": [20]}},
            "cleaning_power_changed": {"enabled": True},
            "obstacle_detected": {"enabled": True, "minimum_confidence": 71},
            "idle_monologue": {"enabled": True, "minimum_interval_minutes": 3,
                               "maximum_interval_minutes": 8, "max_per_job": 1,
                               "remember_events": True, "memory_days": 5,
                               "proximity_radius": 300},
            "maintenance_status": {"enabled": True, "thresholds": {"filter": [25, 10, 0]}},
        }
        with patch("rooms.active_set_name", return_value="default"), \
             patch("rooms.load_events_raw", return_value=events):
            config = optional_events.load_config()
        self.assertEqual(config["battery_below"], [20, 10])
        self.assertTrue(config["docked"])
        self.assertTrue(config["charging_complete"])
        self.assertEqual(config["cleaning_progress"]["minutes"], [30])
        self.assertTrue(config["fan_power_changed"])
        self.assertEqual(config["obstacle_min_confidence"], 71)
        self.assertEqual(config["obstacle_duplicate_radius"], 500)
        self.assertEqual(config["idle_monologue"]["proximity_radius"], 300)
        self.assertEqual(config["maintenance"]["thresholds"]["filter"], [25, 10, 0])

    def test_load_config_validates_obstacle_and_idle_constraints(self):
        for event, expected in (
            ({"obstacle_detected": {"enabled": True, "minimum_confidence": 101}},
             "obstacle_min_confidence"),
            ({"obstacle_detected": {"enabled": True, "duplicate_radius": -1}},
             "obstacle_duplicate_radius"),
            ({"idle_monologue": {"enabled": True, "minimum_interval_minutes": 0}},
             "idle_monologue intervals"),
            ({"idle_monologue": {"enabled": True, "memory_days": 31}},
             "memory_days"),
            ({"idle_monologue": {"enabled": True, "proximity_radius": -1}},
             "proximity_radius"),
        ):
            with self.subTest(event=event), \
                 patch("rooms.active_set_name", return_value="default"), \
                 patch("rooms.load_events_raw", return_value=event), \
                 self.assertRaisesRegex(ValueError, expected):
                optional_events.load_config()

    def test_load_config_exposes_maintenance_thresholds(self):
        events = {"maintenance_status": {"enabled": True, "thresholds": {
            "main_brush": [25, 10, 0], "sensors": [10]}}}
        with patch("rooms.active_set_name", return_value="default"), \
             patch("rooms.load_events_raw", return_value=events):
            config = optional_events.load_config()
        self.assertEqual(config["maintenance"], {"enabled": True, "thresholds": {
            "main_brush": [25, 10, 0], "sensors": [10]}})
        events["maintenance_status"]["thresholds"] = {"filter": [10, 10]}
        with patch("rooms.active_set_name", return_value="default"), \
             patch("rooms.load_events_raw", return_value=events), \
             self.assertRaises(ValueError):
            optional_events.load_config()


class RecentEventMemoryTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.memory = optional_events.RecentEventMemory(Path(self.temp.name) / "memory.json")

    def tearDown(self):
        self.temp.cleanup()

    def test_records_errors_and_obstacles_with_location(self):
        self.memory.record("error3", {"error_code": 3}, location={"room_name": "Kitchen", "x": 1})
        self.memory.record("obstacle_detected", {"description": "dog mess", "confidence": 91,
                          "map_id": 4, "x": 4, "y": 5, "room_name": "Hall"})
        records = json.loads(self.memory.path.read_text())
        self.assertEqual([row["event"] for row in records], ["error3", "obstacle_detected"])
        self.assertEqual(records[0]["x"], 1)
        self.assertIn("dog mess (91% confidence)", records[1]["summary"])

    def test_skips_unknown_events_and_limits_entries(self):
        self.memory.record("untracked", {})
        for index in range(self.memory.MAX_ENTRIES + 2):
            self.memory.record("pause", {"value": index})
        entries = json.loads(self.memory.path.read_text())
        self.assertEqual(len(entries), self.memory.MAX_ENTRIES)
        self.assertEqual(entries[0]["value"], 2)

    def test_summary_filters_by_age_and_proximity(self):
        now = datetime.now().astimezone()
        entries = [
            {"time": now.isoformat(), "event": "error3", "summary": "error 3", "map_id": 8,
             "x": 10, "y": 10, "room_name": "Kitchen"},
            {"time": (now - timedelta(days=10)).isoformat(), "event": "pause",
             "summary": "old pause", "map_id": 8, "x": 11, "y": 10},
            {"time": now.isoformat(), "event": "obstacle_detected", "summary": "cable",
             "map_id": 9, "x": 10, "y": 10},
        ]
        self.memory.path.write_text(json.dumps(entries))
        result = self.memory.summary(7, location={"map_id": 8, "x": 9, "y": 10},
                                     proximity_radius=5)
        self.assertIn("error 3 in Kitchen", result)
        self.assertNotIn("old pause", result)
        self.assertNotIn("cable", result)

    def test_corrupt_storage_is_treated_as_empty(self):
        self.memory.path.write_text("{")
        self.assertEqual(self.memory.summary(), "No recent robot events are stored.")


class ConsumableMaintenanceTrackerTest(unittest.TestCase):
    def test_percentage_thresholds_fire_once_and_rearm_after_reset(self):
        from roborock.data.v1.v1_containers import MAIN_BRUSH_REPLACE_TIME

        tracker = optional_events.ConsumableMaintenanceTracker()
        thresholds = {"main_brush": [25, 10, 0]}
        self.assertEqual(tracker.update({"main_brush_work_time": 800_000}, thresholds), [])
        event = tracker.update({"main_brush_work_time": 810_000}, thresholds)
        self.assertEqual(event[0][1]["threshold"], 25)
        self.assertEqual(event[0][1]["remaining_percent"], 25)
        self.assertEqual(tracker.update({"main_brush_work_time": 810_000}, thresholds), [])
        event = tracker.update({"main_brush_work_time": 799_000}, thresholds)
        self.assertEqual(event, [])
        event = tracker.update({"main_brush_work_time": 810_000}, thresholds)
        self.assertEqual(event[0][1]["threshold"], 25)
        event = tracker.update({"main_brush_work_time": 1_000_000}, thresholds)
        self.assertEqual(event[0][1]["threshold"], 10)
        event = tracker.update({"main_brush_work_time": MAIN_BRUSH_REPLACE_TIME}, thresholds)
        self.assertEqual(event[0][1]["threshold"], 0)
        self.assertEqual(tracker.update({"main_brush_work_time": 0}, thresholds), [])
        tracker.update({"main_brush_work_time": 0}, thresholds)
        event = tracker.update({"main_brush_work_time": 810_000}, thresholds)
        self.assertEqual(event[0][1]["threshold"], 25)

    def test_missing_or_invalid_consumable_values_are_ignored(self):
        tracker = optional_events.ConsumableMaintenanceTracker()
        self.assertEqual(tracker.update(None, {"main_brush": [25]}), [])
        self.assertEqual(tracker.update([], {"main_brush": [25]}), [])


class IdleMonologueSchedulerTest(unittest.TestCase):
    def test_schedule_limits_count_and_resets_after_job(self):
        scheduler = optional_events.IdleMonologueScheduler()
        options = {"idle_monologue": {"enabled": True, "minimum_interval_minutes": 1,
                                      "maximum_interval_minutes": 2, "max_per_job": 1}}
        cleaning = {"state": State.cleaning}
        with patch.object(optional_events.random, "uniform", return_value=1):
            self.assertFalse(scheduler.ready(cleaning, options, 10))
            self.assertTrue(scheduler.ready(cleaning, options, 70))
            scheduler.announced(options, 70)
            self.assertFalse(scheduler.ready(cleaning, options, 1000))
            self.assertFalse(scheduler.ready({"state": State.idle}, options, 1001))
            self.assertEqual(scheduler.count, 0)

    def test_paused_cleaning_is_a_job_but_never_ready_to_speak(self):
        scheduler = optional_events.IdleMonologueScheduler()
        options = {"idle_monologue": {"enabled": True}}
        self.assertFalse(scheduler.ready({"state": State.paused, "in_cleaning": 3}, options, 0))
        self.assertTrue(scheduler.in_job)

    def test_used_audio_is_kept_for_job_and_cleared_after_job(self):
        scheduler = optional_events.IdleMonologueScheduler()
        options = {"idle_monologue": {"enabled": True, "max_per_job": 3}}
        cleaning = {"state": State.cleaning}
        scheduler.ready(cleaning, options, 0)
        scheduler.announced(options, 1, "idle_monologue_1.wav")
        self.assertEqual(scheduler.used_audio, {"idle_monologue_1.wav"})
        scheduler.ready({"state": State.idle}, options, 2)
        self.assertEqual(scheduler.used_audio, set())

if __name__ == "__main__":
    unittest.main()
