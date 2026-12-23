import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from map_events import MapEventTracker


def map_data(room, obstacles=(), position=(10.0, 20.0)):
    location = SimpleNamespace(x=position[0], y=position[1]) if position else None
    return SimpleNamespace(vacuum_room=room, vacuum_position=location,
                           obstacles=list(obstacles), obstacles_with_photo=[])


def obstacle(x, y, kind=1, description="a cable", confidence=88, photo="photo-1"):
    details = SimpleNamespace(type=kind, description=description,
                              confidence_level=confidence, photo_name=photo)
    return SimpleNamespace(x=x, y=y, details=details)


class MapEventTrackerTest(unittest.TestCase):
    def setUp(self):
        self.tracker = MapEventTracker()
        self.parsed = None
        self.tracker.parser = Mock(parse=Mock(side_effect=lambda _: self.parsed))

    def test_room_name_variants_and_invalid_data(self):
        maps = [{"map_info": [{"map_flag": 7, "rooms": [
            {"id": 1, "iot_name": "Kitchen"}, {"id": 2, "name": "Hall"}, {"id": 3}]}]}]
        self.assertEqual(MapEventTracker.room_names(maps, 7),
                         {1: "Kitchen", 2: "Hall", 3: "room 3"})
        self.assertEqual(MapEventTracker.room_names(maps, 9), {})
        self.assertEqual(MapEventTracker.room_names(None, 7), {})
        self.parsed = None
        self.assertEqual(self.tracker.update(b"invalid", map_id=7), [])

    def test_seeds_existing_obstacles_then_announces_new_obstacle(self):
        self.parsed = SimpleNamespace(map_data=map_data(4, [obstacle(2, 3)]))
        self.assertEqual(self.tracker.update(b"first", map_id=7, room_names={4: "Kitchen"}), [])
        self.parsed = SimpleNamespace(map_data=map_data(4, [obstacle(2, 3), obstacle(800, 900)]))
        result = self.tracker.update(b"second", map_id=7, room_names={4: "Kitchen"})
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0].event, "obstacle_detected")
        self.assertEqual(result[0].data["room_name"], "Kitchen")
        self.assertEqual(result[0].data["confidence"], 88)
        self.assertEqual(self.tracker.location["x"], 10.0)

    def test_room_change_emits_enter_and_inferred_cleaned(self):
        self.parsed = SimpleNamespace(map_data=map_data(1))
        self.tracker.update(b"first", map_id=7, room_names={1: "Kitchen", 2: "Hall"},
                            room_cleaning=True)
        self.parsed = SimpleNamespace(map_data=map_data(2, position=(30.0, 40.0)))
        result = self.tracker.update(b"second", map_id=7,
                                     room_names={1: "Kitchen", 2: "Hall"}, room_cleaning=True)
        self.assertEqual([item.event for item in result], ["room_cleaned", "room_entered"])
        self.assertTrue(result[0].data["inferred"])
        self.assertEqual(result[0].data["room_name"], "Kitchen")
        self.assertEqual(result[1].data["room_name"], "Hall")

    def test_map_change_resets_room_and_obstacle_history(self):
        self.parsed = SimpleNamespace(map_data=map_data(1, [obstacle(2, 3)]))
        self.tracker.update(b"first", map_id=7)
        self.parsed = SimpleNamespace(map_data=map_data(2, [obstacle(2, 3)]))
        result = self.tracker.update(b"second", map_id=8)
        self.assertEqual(result, [])
        self.assertEqual(self.tracker.location["map_id"], 8)

    def test_same_type_obstacle_is_deduplicated_within_radius(self):
        self.parsed = SimpleNamespace(map_data=map_data(4, [obstacle(1000, 1000)]))
        self.tracker.update(b"first", map_id=7)
        self.parsed = SimpleNamespace(map_data=map_data(4, [
            obstacle(1300, 1400), obstacle(1700, 1000), obstacle(1300, 1400, kind=2),
        ]))
        result = self.tracker.update(b"second", map_id=7)
        self.assertEqual(len(result), 2)
        self.assertEqual([item.data["type"] for item in result], [1, 2])

    def test_obstacle_deduplication_radius_is_configurable(self):
        self.parsed = SimpleNamespace(map_data=map_data(4, [obstacle(100, 100)]))
        self.tracker.update(b"first", map_id=7)
        self.parsed = SimpleNamespace(map_data=map_data(4, [obstacle(200, 200)]))
        result = self.tracker.update(b"second", map_id=7, obstacle_duplicate_radius=100)
        self.assertEqual(len(result), 1)


if __name__ == "__main__":
    unittest.main()
