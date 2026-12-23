"""Convert Roborock map deltas into structured semantic announcements."""
from dataclasses import dataclass
import math

from roborock.map.map_parser import MapParser, MapParserConfig


@dataclass(frozen=True)
class Announcement:
    event: str
    text: str
    data: dict


class MapEventTracker:
    """Detect current-room transitions and newly reported obstacles."""

    def __init__(self):
        self.parser = MapParser(MapParserConfig())
        self.map_id = object()
        self.room_id = None
        self.obstacles = []
        self.seeded = False
        self.location = {}

    @staticmethod
    def room_names(maps_response, current_map):
        if isinstance(maps_response, list) and maps_response:
            maps_response = maps_response[0]
        if not isinstance(maps_response, dict):
            return {}
        for info in maps_response.get("map_info", []) or []:
            if not isinstance(info, dict) or info.get("map_flag", info.get("mapFlag")) != current_map:
                continue
            names = {}
            for room in info.get("rooms", []) or []:
                if isinstance(room, dict) and isinstance(room.get("id"), int):
                    name = room.get("iot_name") or room.get("name") or f"room {room['id']}"
                    names[room["id"]] = str(name)
            return names
        return {}

    def update(self, map_bytes, *, map_id=None, room_names=None, room_cleaning=False,
               obstacle_duplicate_radius=500):
        parsed = self.parser.parse(map_bytes)
        data = parsed.map_data if parsed else None
        if data is None:
            return []
        if map_id != self.map_id:
            self.map_id = map_id
            self.room_id = None
            self.obstacles.clear()
            self.seeded = False

        result = []
        room_id = data.vacuum_room
        position = data.vacuum_position
        self.location = {"map_id": map_id}
        if position is not None:
            self.location.update({"x": position.x, "y": position.y})
        if room_id is not None:
            self.location["room_id"] = room_id
            if room_names and room_id in room_names:
                self.location["room_name"] = room_names[room_id]
        if room_id is not None:
            if self.room_id is not None and room_id != self.room_id:
                if room_cleaning:
                    previous_name = (room_names or {}).get(self.room_id, f"room {self.room_id}")
                    result.append(Announcement("room_cleaned", "", {
                        "map_id": map_id, "room_id": self.room_id,
                        "room_name": previous_name, "inferred": True,
                        **({"x": position.x, "y": position.y} if position is not None else {}),
                    }))
                room_name = (room_names or {}).get(room_id, f"room {room_id}")
                result.append(Announcement("room_entered", "", {
                    "map_id": map_id, "room_id": room_id, "room_name": room_name,
                    **({"x": position.x, "y": position.y} if position is not None else {}),
                }))
            self.room_id = room_id

        obstacles = (data.obstacles_with_photo or []) + (data.obstacles or [])
        for obstacle in obstacles:
            details = obstacle.details
            key = (float(obstacle.x), float(obstacle.y), details.type)
            radius_squared = obstacle_duplicate_radius ** 2
            if any(kind == details.type and
                   (x - key[0]) ** 2 + (y - key[1]) ** 2 <= radius_squared
                   for x, y, kind in self.obstacles):
                continue
            self.obstacles.append(key)
            if not self.seeded:
                continue
            description = details.description or f"tunnistamaton este ({details.type})"
            confidence = details.confidence_level
            obstacle_context = {
                "map_id": map_id, "type": details.type, "description": description,
                "confidence": confidence, "photo_id": details.photo_name,
                "x": obstacle.x, "y": obstacle.y,
            }
            if self.room_id is not None:
                obstacle_context["room_id"] = self.room_id
                if room_names and self.room_id in room_names:
                    obstacle_context["room_name"] = room_names[self.room_id]
            result.append(Announcement("obstacle_detected", "", obstacle_context))
        self.seeded = True
        return result
