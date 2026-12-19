"""Opt-in status-derived announcements for telemetry milestones."""
from numbers import Real

from roborock.data.v1.v1_code_mappings import RoborockStateCode as State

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
    progress = milestone.get("thresholds", {}) if milestone.get("enabled") is True else {}
    value = {
        "battery_below": battery.get("thresholds", []) if battery.get("enabled") is True else [],
        "docked": enabled("docked"),
        "charging_complete": enabled("charging_complete"),
        "cleaning_progress": progress,
        "fan_power_changed": enabled("cleaning_power_changed"),
        "obstacle_min_confidence": obstacle.get("minimum_confidence", 0),
    }
    minimum = value.get("obstacle_min_confidence", 0)
    if (isinstance(minimum, bool) or not isinstance(minimum, Real)
            or not 0 <= minimum <= 100):
        raise ValueError("obstacle_min_confidence must be a number from 0 to 100")
    return value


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
