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
    progress = milestone.get("thresholds", {}) if milestone.get("enabled") is True else {}
    value = {
        "battery_below": battery.get("thresholds", []) if battery.get("enabled") is True else [],
        "docked": enabled("docked"),
        "charging_complete": enabled("charging_complete"),
        "cleaning_progress": progress,
        "fan_power_changed": enabled("cleaning_power_changed"),
        "obstacle_min_confidence": obstacle.get("minimum_confidence", 0),
        "idle_monologue": {
            "enabled": idle.get("enabled") is True,
            "minimum_interval_minutes": idle.get("minimum_interval_minutes", 8),
            "maximum_interval_minutes": idle.get("maximum_interval_minutes", 15),
            "max_per_job": idle.get("max_per_job", 2),
            "remember_events": idle.get("remember_events") is True,
            "memory_days": idle.get("memory_days", 7),
        },
    }
    minimum = value.get("obstacle_min_confidence", 0)
    if (isinstance(minimum, bool) or not isinstance(minimum, Real)
            or not 0 <= minimum <= 100):
        raise ValueError("obstacle_min_confidence must be a number from 0 to 100")
    idle = value["idle_monologue"]
    low, high, count, days = (idle["minimum_interval_minutes"],
                              idle["maximum_interval_minutes"], idle["max_per_job"],
                              idle["memory_days"])
    if (isinstance(low, bool) or not isinstance(low, Real) or low < 1
            or isinstance(high, bool) or not isinstance(high, Real) or high < low
            or isinstance(count, bool) or not isinstance(count, int) or count < 0):
        raise ValueError("idle_monologue intervals must be >= 1 minute and ordered; max_per_job must be >= 0")
    if isinstance(days, bool) or not isinstance(days, int) or not 1 <= days <= 30:
        raise ValueError("idle_monologue.memory_days must be a whole number from 1 to 30")
    return value


class RecentEventMemory:
    """Keep a small local history of map-reported objects for AI context."""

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

    def record(self, event, context, *, room_id=None, room_name=None, retention_days=7):
        if event != "obstacle_detected":
            return
        item = {
            "time": datetime.now().astimezone().isoformat(timespec="seconds"),
            "description": str(context.get("description") or "unknown object")[:120],
            "type": context.get("type"),
            "confidence": context.get("confidence"),
            "room_id": room_id,
            "room_name": room_name,
        }
        entries = self._within_days(self._load(), retention_days)
        entries.append(item)
        self._save(entries[-self.MAX_ENTRIES:])

    def summary(self, days=7, limit=5):
        entries = self._within_days(self._load(), days)
        recent = [(datetime.fromisoformat(item["time"]), item) for item in entries]
        if entries != self._load():
            self._save(entries[-self.MAX_ENTRIES:])
        recent = recent[-limit:]
        if not recent:
            return "No recent map-reported object detections are stored."
        lines = []
        today = datetime.now().astimezone().date()
        for when, item in recent:
            age = (today - when.astimezone().date()).days
            when_text = "today" if age == 0 else "yesterday" if age == 1 else f"{age} days ago"
            place = item.get("room_name")
            confidence = item.get("confidence")
            detail = f", {confidence}% confidence" if isinstance(confidence, Real) else ""
            location = f" in {place}" if isinstance(place, str) and place else ""
            lines.append(f"{when_text}: {item.get('description', 'unknown object')}{location}{detail}")
        return "; ".join(lines)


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
        }.get(event, False)


class IdleMonologueScheduler:
    """Schedule a few low-priority, randomized announcements per cleaning job."""

    def __init__(self):
        self.in_job = False
        self.count = 0
        self.next_at = None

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
            return False
        if not self.in_job:
            self.in_job = True
            self.count = 0
            self.next_at = self._schedule(now, config)
        if config.get("enabled") is not True or self.count >= config.get("max_per_job", 2):
            return False
        if self.next_at is None:
            self.next_at = self._schedule(now, config)
        return current.get("state") in CLEANING and now >= self.next_at

    def announced(self, options, now):
        config = options.get("idle_monologue", {}) if isinstance(options, dict) else {}
        config = config if isinstance(config, dict) else {}
        self.count += 1
        self.next_at = (None if self.count >= config.get("max_per_job", 2)
                        else self._schedule(now, config))
