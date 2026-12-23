"""Opt-in status-derived announcements for telemetry milestones."""
import random
import json
from datetime import datetime, timedelta
from numbers import Real
from pathlib import Path

from roborock.data.v1.v1_code_mappings import RoborockStateCode as State
import runtime_paths

CLEANING = {State.cleaning, State.spot_cleaning, State.zoned_cleaning, State.segment_cleaning}


def load_config(name=None):
    """Build trigger policy from the same event entries that define announcements."""
    import rooms

    name = name or rooms.active_set_name()
    events = rooms.load_events_raw(name)

    def enabled(event):
        entry = events.get(event, {})
        return isinstance(entry, dict) and entry.get("enabled") is True

    battery = events.get("battery_low", {})
    docked = events.get("docked", {})
    complete = events.get("charging_complete", {})
    milestone = events.get("cleaning_milestone", {})
    fan = events.get("cleaning_power_changed", {})
    obstacle = events.get("obstacle_detected", {})
    idle = events.get("idle_monologue", {})
    idle = idle if isinstance(idle, dict) else {}
    maintenance = events.get("maintenance_status", {})
    maintenance = maintenance if isinstance(maintenance, dict) else {}
    progress = milestone.get("thresholds", {}) if milestone.get("enabled") is True else {}
    value = {
        "battery_below": battery.get("thresholds", []) if battery.get("enabled") is True else [],
        "docked": enabled("docked"),
        "charging_complete": enabled("charging_complete"),
        "cleaning_progress": progress,
        "fan_power_changed": enabled("cleaning_power_changed"),
        "obstacle_min_confidence": obstacle.get("minimum_confidence", 0),
        "obstacle_duplicate_radius": obstacle.get("duplicate_radius", 500),
        "maintenance": {
            "enabled": maintenance.get("enabled") is True,
            "thresholds": maintenance.get("thresholds", {}),
        },
        "idle_monologue": {
            "enabled": idle.get("enabled") is True,
            "minimum_interval_minutes": idle.get("minimum_interval_minutes", 8),
            "maximum_interval_minutes": idle.get("maximum_interval_minutes", 15),
            "max_per_job": idle.get("max_per_job", 2),
            "remember_events": idle.get("remember_events") is True,
            "memory_days": idle.get("memory_days", 7),
            "proximity_radius": idle.get("proximity_radius", 1000),
        },
    }
    minimum = value.get("obstacle_min_confidence", 0)
    if (isinstance(minimum, bool) or not isinstance(minimum, Real)
            or not 0 <= minimum <= 100):
        raise ValueError("obstacle_min_confidence must be a number from 0 to 100")
    radius = value["obstacle_duplicate_radius"]
    if (isinstance(radius, bool) or not isinstance(radius, Real)
            or not 0 <= radius <= 5000):
        raise ValueError("obstacle_duplicate_radius must be a map distance from 0 to 5000")
    idle = value["idle_monologue"]
    low, high, count, days, radius = (idle["minimum_interval_minutes"],
                              idle["maximum_interval_minutes"], idle["max_per_job"],
                              idle["memory_days"], idle["proximity_radius"])
    if (isinstance(low, bool) or not isinstance(low, Real) or low < 1
            or isinstance(high, bool) or not isinstance(high, Real) or high < low
            or isinstance(count, bool) or not isinstance(count, int) or count < 0):
        raise ValueError("idle_monologue intervals must be >= 1 minute and ordered; max_per_job must be >= 0")
    if isinstance(days, bool) or not isinstance(days, int) or not 1 <= days <= 30:
        raise ValueError("idle_monologue.memory_days must be a whole number from 1 to 30")
    if isinstance(radius, bool) or not isinstance(radius, int) or radius < 0:
        raise ValueError("idle_monologue.proximity_radius must be a non-negative integer")
    maintenance = value["maintenance"]
    thresholds = maintenance["thresholds"]
    supported_parts = {"main_brush", "side_brush", "filter", "sensors"}
    if not isinstance(thresholds, dict) or set(thresholds) - supported_parts:
        raise ValueError("maintenance_status.thresholds must map supported component names to arrays")
    for part, values in thresholds.items():
        if (not isinstance(values, list) or any(
                isinstance(item, bool) or not isinstance(item, Real) or not 0 <= item <= 100
                for item in values) or len(values) != len(set(values))):
            raise ValueError(f"maintenance_status.thresholds.{part} must contain unique percentages from 0 to 100")
    if maintenance["enabled"] and not any(thresholds.values()):
        raise ValueError("maintenance_status needs at least one configured component threshold")
    return value


class ConsumableMaintenanceTracker:
    """Emit maintenance alerts once per downward percentage threshold crossing."""

    COMPONENTS = {
        "main_brush": ("main_brush_work_time", "main_brush_time_left", "Main brush"),
        "side_brush": ("side_brush_work_time", "side_brush_time_left", "Side brush"),
        "filter": ("filter_work_time", "filter_time_left", "Filter"),
        "sensors": ("sensor_dirty_time", "sensor_time_left", "Sensors"),
    }

    def __init__(self):
        self.fired = set()

    @staticmethod
    def percentages(consumable):
        """Convert library consumable elapsed/remaining times to percentages."""
        from roborock.data import Consumable

        if isinstance(consumable, Consumable):
            parsed = consumable
        elif isinstance(consumable, dict):
            try:
                parsed = Consumable.from_dict(consumable)
            except (TypeError, ValueError):
                return {}
        else:
            return {}
        result = {}
        for component, (used_name, left_name, _label) in ConsumableMaintenanceTracker.COMPONENTS.items():
            used = getattr(parsed, used_name, None)
            left = getattr(parsed, left_name, None)
            if (isinstance(used, bool) or not isinstance(used, Real)
                    or isinstance(left, bool) or not isinstance(left, Real)):
                continue
            lifetime = used + left
            if lifetime <= 0:
                continue
            result[component] = max(0, min(100, round(100 * left / lifetime)))
        return result

    def update(self, consumable, thresholds):
        percentages = self.percentages(consumable)
        announcements = []
        for component, remaining in percentages.items():
            configured = thresholds.get(component, []) if isinstance(thresholds, dict) else []
            for threshold in configured:
                key = (component, threshold)
                if remaining > threshold:
                    self.fired.discard(key)
            reached = [threshold for threshold in configured if remaining <= threshold
                       and (component, threshold) not in self.fired]
            if reached:
                threshold = min(reached)
                self.fired.add((component, threshold))
                label = self.COMPONENTS[component][2]
                announcements.append(("maintenance_status", {
                    "component": component,
                    "component_name": label,
                    "remaining_percent": remaining,
                    "threshold": threshold,
                }))
        return announcements


class RecentEventMemory:
    """Keep a small local history of monitor events for AI context."""

    PATH = runtime_paths.DATA_DIR / "event-memory.json"
    MAX_ENTRIES = 50

    def __init__(self, path=None):
        self.path = Path(path or self.PATH)

    def _load(self):
        try:
            value = json.loads(self.path.read_text())
        except (FileNotFoundError, json.JSONDecodeError, OSError):
            return []
        return value if isinstance(value, list) else []

    def _within_days(self, entries, days):
        cutoff = datetime.now().astimezone() - timedelta(days=days)
        kept = []
        for item in entries:
            if not isinstance(item, dict):
                continue
            try:
                when = datetime.fromisoformat(item["time"])
                if when.tzinfo is None:
                    when = when.astimezone()
            except (KeyError, TypeError, ValueError):
                continue
            if when >= cutoff:
                kept.append(item)
        return kept

    def _save(self, entries):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(entries, indent=2, ensure_ascii=False) + "\n")

    @staticmethod
    def _summary(event, context):
        if event == "obstacle_detected":
            label = f"detected {context.get('description') or 'an unknown object'}"
            confidence = context.get("confidence")
            if isinstance(confidence, Real):
                label += f" ({confidence}% confidence)"
            return label
        if event.startswith("error"):
            code = context.get("error_code")
            return f"encountered {event.replace('_', ' ')}" + (f" (code {code})" if code else "")
        if event == "room_entered":
            return f"entered {context.get('room_name') or 'a room'}"
        if event == "room_cleaned":
            return f"finished cleaning {context.get('room_name') or 'a room'}"
        return event.replace("_", " ")

    def record(self, event, context, *, location=None, retention_days=7):
        remembered = {
            "room_entered", "room_cleaned", "obstacle_detected", "bin_out", "bin_in",
            "pause", "resume_clean", "start", "clean_finish", "room_complete",
            "zone_complete", "home", "charging", "charging_complete", "docked",
            "battery_low", "cleaning_milestone", "cleaning_power_changed",
            "positioning", "goto", "goto_complete",
        }
        if event not in remembered and not event.startswith("error"):
            return
        context = context if isinstance(context, dict) else {}
        location = location if isinstance(location, dict) else {}
        item = {
            "time": datetime.now().astimezone().isoformat(timespec="seconds"),
            "event": event,
            "summary": self._summary(event, context)[:200],
            "map_id": context.get("map_id", location.get("map_id")),
            "x": context.get("x", location.get("x")),
            "y": context.get("y", location.get("y")),
            "room_id": context.get("room_id", location.get("room_id")),
            "room_name": context.get("room_name", location.get("room_name")),
        }
        for key in ("description", "type", "confidence", "error_code", "battery",
                    "metric", "value", "threshold", "fan_power"):
            value = context.get(key)
            if isinstance(value, str | int | float | bool | type(None)):
                item[key] = value
        entries = self._within_days(self._load(), retention_days)
        entries.append(item)
        self._save(entries[-self.MAX_ENTRIES:])

    def summary(self, days=7, limit=5, *, location=None, proximity_radius=0):
        entries = self._within_days(self._load(), days)
        recent = [(datetime.fromisoformat(item["time"]), item) for item in entries]
        if entries != self._load():
            self._save(entries[-self.MAX_ENTRIES:])
        location = location if isinstance(location, dict) else {}
        x, y = location.get("x"), location.get("y")
        map_id = location.get("map_id")
        nearby = []
        has_position = (proximity_radius > 0 and isinstance(x, Real)
                        and isinstance(y, Real) and map_id is not None)
        if has_position:
            for when, item in recent:
                if item.get("map_id") != map_id:
                    continue
                px, py = item.get("x"), item.get("y")
                if not isinstance(px, Real) or not isinstance(py, Real):
                    continue
                distance = ((x - px) ** 2 + (y - py) ** 2) ** 0.5
                if distance <= proximity_radius:
                    nearby.append((when, item, distance))
        selected = ([(when, item) for when, item, _ in
                     sorted(nearby, key=lambda match: match[2])[:limit]]
                    if has_position else recent[-limit:])
        if not selected:
            if has_position:
                return "No recent robot events near the current map position."
            return "No recent robot events are stored."
        lines = []
        today = datetime.now().astimezone().date()
        for when, item in selected:
            age = (today - when.astimezone().date()).days
            when_text = "today" if age == 0 else "yesterday" if age == 1 else f"{age} days ago"
            place = item.get("room_name")
            location = f" in {place}" if isinstance(place, str) and place else ""
            item_text = item.get("summary", item.get("event", "unknown event"))
            lines.append(f"{when_text}: {item_text}{location}")
        label = "Events near this map position" if nearby else "Recent robot events"
        return f"{label}: " + "; ".join(lines)


def _thresholds(values):
    if not isinstance(values, list):
        return []
    return sorted({float(value) for value in values
                   if isinstance(value, Real) and not isinstance(value, bool) and value > 0})


class OptionalStatusEvents:
    """Detect configured status edges. Missing options are disabled by default."""

    def __init__(self):
        self.battery_fired = set()
        self.progress_fired = {"area_m2": set(), "minutes": set()}
        self.cleaning_session = False

    def select(self, previous, current, options=None):
        options = options if isinstance(options, dict) else {}
        if not previous or current.get("dnd_enabled") != 0:
            self.cleaning_session = current.get("state") in CLEANING
            return []

        result = []
        old_battery, battery = previous.get("battery"), current.get("battery")
        for threshold in _thresholds(options.get("battery_below")):
            # Five percentage points above the threshold re-arms a warning.
            if isinstance(battery, Real) and battery >= threshold + 5:
                self.battery_fired.discard(threshold)
            if (isinstance(old_battery, Real) and isinstance(battery, Real)
                    and old_battery > threshold >= battery
                    and threshold not in self.battery_fired):
                self.battery_fired.add(threshold)
                result.append(("battery_low", {"battery": battery, "threshold": threshold}))
                break

        old_state, state = previous.get("state"), current.get("state")
        if (options.get("charging_complete") is True and state == State.charging_complete
                and old_state != State.charging_complete):
            result.append(("charging_complete", {"battery": current.get("battery")}))

        progress = options.get("cleaning_progress")
        progress = progress if isinstance(progress, dict) else {}
        in_cleaning = state in CLEANING
        old_area = previous.get("clean_area")
        area = current.get("clean_area")
        old_time = previous.get("clean_time")
        elapsed = current.get("clean_time")
        new_session = in_cleaning and (
            not self.cleaning_session
            or (isinstance(old_time, Real) and isinstance(elapsed, Real) and elapsed < old_time)
            or (isinstance(old_area, Real) and isinstance(area, Real) and area < old_area)
        )
        if new_session:
            # Seed already-passed milestones so starting/resuming a job does
            # not announce progress that happened before this monitor sample.
            self.progress_fired = {
                "area_m2": {m for m in _thresholds(progress.get("area_m2"))
                            if isinstance(area, Real) and area / 1_000_000 >= m},
                "minutes": {m for m in _thresholds(progress.get("minutes"))
                            if isinstance(elapsed, Real) and elapsed / 60 >= m},
            }
        if in_cleaning:
            for key, old_value, value, scale in (
                ("area_m2", old_area, area, 1_000_000),
                ("minutes", old_time, elapsed, 60),
            ):
                if not isinstance(old_value, Real) or not isinstance(value, Real):
                    continue
                before, after = old_value / scale, value / scale
                for threshold in _thresholds(progress.get(key)):
                    if (before < threshold <= after
                            and threshold not in self.progress_fired[key]):
                        self.progress_fired[key].add(threshold)
                        result.append(("cleaning_milestone", {
                            "metric": key, "value": after, "threshold": threshold,
                        }))
                        break
        elif self.cleaning_session:
            self.progress_fired = {"area_m2": set(), "minutes": set()}
        self.cleaning_session = in_cleaning

        if (options.get("fan_power_changed") is True and in_cleaning
                and old_state == state and previous.get("fan_power") is not None
                and current.get("fan_power") is not None
                and previous.get("fan_power") != current.get("fan_power")):
            result.append(("cleaning_power_changed", {
                "previous_fan_power": previous.get("fan_power"),
                "fan_power": current.get("fan_power"),
            }))

        return result

    @staticmethod
    def enabled(event, options):
        options = options if isinstance(options, dict) else {}
        progress = options.get("cleaning_progress")
        progress = progress if isinstance(progress, dict) else {}
        return {
            "battery_low": bool(_thresholds(options.get("battery_below"))),
            "docked": options.get("docked") is True,
            "charging_complete": options.get("charging_complete") is True,
            "cleaning_milestone": bool(
                _thresholds(progress.get("area_m2")) or _thresholds(progress.get("minutes"))
            ),
            "cleaning_power_changed": options.get("fan_power_changed") is True,
            "maintenance_status": (isinstance(options.get("maintenance"), dict)
                                   and options["maintenance"].get("enabled") is True),
        }.get(event, False)


class IdleMonologueScheduler:
    """Schedule a few low-priority, randomized announcements per cleaning job."""

    def __init__(self):
        self.in_job = False
        self.count = 0
        self.next_at = None
        self.used_audio = set()

    @staticmethod
    def _active_job(current):
        state = current.get("state")
        return (state in CLEANING or
                (state == State.paused and current.get("in_cleaning") in (1, 2, 3, 11)))

    @staticmethod
    def _schedule(now, config):
        low = config.get("minimum_interval_minutes", 8)
        high = config.get("maximum_interval_minutes", 15)
        return now + random.uniform(low, high) * 60

    def ready(self, current, options, now):
        config = options.get("idle_monologue", {}) if isinstance(options, dict) else {}
        config = config if isinstance(config, dict) else {}
        active = self._active_job(current)
        if not active:
            self.in_job = False
            self.count = 0
            self.next_at = None
            self.used_audio.clear()
            return False
        if not self.in_job:
            self.in_job = True
            self.count = 0
            self.next_at = self._schedule(now, config)
            self.used_audio.clear()
        if config.get("enabled") is not True or self.count >= config.get("max_per_job", 2):
            return False
        if self.next_at is None:
            self.next_at = self._schedule(now, config)
        return current.get("state") in CLEANING and now >= self.next_at

    def announced(self, options, now, audio_file=None):
        config = options.get("idle_monologue", {}) if isinstance(options, dict) else {}
        config = config if isinstance(config, dict) else {}
        self.count += 1
        if isinstance(audio_file, str) and audio_file:
            self.used_audio.add(audio_file)
        self.next_at = (None if self.count >= config.get("max_per_job", 2)
                        else self._schedule(now, config))
