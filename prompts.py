"""Announce status changes using the robot’s Finnish recordings."""
import argparse
import asyncio
import time
from contextlib import nullcontext
from pathlib import Path

from roborock.data.v1.v1_code_mappings import RoborockStateCode as State

from roborock_voice_server import connect, encode_clip, muted_session, play, play_boosted, volume
import server_config

WAV = Path(__file__).resolve().parent / "wav"
CLEANING = {
    State.cleaning: ("start", "resume_clean"),
    State.spot_cleaning: ("spot", "resume_spot"),
    State.zoned_cleaning: ("zone", "resume_zone"),
    State.segment_cleaning: ("room", "resume_room"),
}


def prompt(previous, current):
    """Emit one prompt at a transition. Never replay a snapshot on startup."""
    if not previous or current.get("dnd_enabled") != 0:
        return None
    error = current.get("error_code")
    if error != 0:
        if error == previous.get("error_code"):
            return None
        if error == 9:
            return "bin_out"  # no_dustbin: bin removed
        if error in range(1, 20) or error in (21, 22, 23, 24):
            return f"error{error}"
        return "error_internal" if error == 32 else None
    if previous.get("error_code") == 9:
        return "bin_in"  # dustbin re-attached, error cleared
    old, new = previous.get("state"), current.get("state")
    if old == new or old is None:
        # A task can finish while the state remains "returning home". The
        # in_cleaning flag is the reliable completion signal for that case.
        if old is None:
            return None
    completed = (old in CLEANING and previous.get("in_cleaning") in (1, 2, 3, 11)
                 and current.get("in_cleaning") == 0
                 and new in (State.returning_home, State.docking, State.charging, State.idle))
    if completed:
        if old == State.segment_cleaning:
            return "room_complete"
        if old == State.zoned_cleaning:
            return "zone_complete"
        return "clean_finish"
    if old == new:
        return None
    if new in CLEANING:
        return CLEANING[new][int(old == State.paused)]
    if new == State.paused and old in CLEANING:
        return "pause"
    if new == State.returning_home:
        return "home"
    if new == State.charging and old not in (State.charging_complete, State.charging_problem):
        return "charging"
    if new == State.going_to_target:
        return "goto"
    # Pin & Go can be paused while still travelling. Only the transition to
    # idle indicates that the target has actually been reached.
    if old == State.going_to_target and new == State.idle:
        return "goto_complete"
    if new == State.remote_control_active:
        return "remote"
    if old == State.remote_control_active and new in (State.paused, State.idle, State.charging):
        return "remote_complete"
    return None


class FaultNotifications:
    """Remember a brief fault that cleared between polls while the robot stopped."""

    def __init__(self):
        self.code = 0
        self.received = 0

    def record(self, code):
        print(time.strftime("%H:%M:%S"), "Fault notification", code, flush=True)
        if code:
            self.code = code
            self.received = time.monotonic()

    def recent(self, previous, current):
        code, self.code = self.code, 0
        if (not code or not previous or current.get("error_code") != 0
                or previous.get("error_code") == code or current.get("dnd_enabled") != 0
                or time.monotonic() - self.received > 10):
            return None
        # Bin removal can be reported as a short DP 120 notification while
        # status remains idle; other transient faults must have stopped the bot.
        if code != 9 and current.get("state") not in (State.paused, State.error):
            return None
        return prompt(previous, dict(current, error_code=code))


class CleaningDelay:
    """Let the robot finish its own startup and positioning prompts while muted."""

    def __init__(self):
        self.pending = None
        self.pending_state = None
        self.ready_at = 0
        self.locating_since = None
        self.announced = False

    def select(self, current, clip, now):
        state = current.get("state")
        navigating = state in CLEANING or state == State.returning_home
        locating = current.get("is_locating") == 1 and navigating
        if not locating:
            self.locating_since = None
            self.announced = False
        if current.get("error_code") != 0 or current.get("dnd_enabled") != 0:
            self.pending = None
            return clip
        if clip and clip.startswith("error"):
            self.pending = None
            return clip
        if not navigating and state != State.paused:
            self.pending = None
            return clip
        if clip:
            self.pending = clip
            self.pending_state = state
            self.ready_at = now + (3 if state == State.paused else 8)
        elif self.pending and self.pending_state != state:
            self.pending = None
        if locating:
            self.ready_at = max(self.ready_at, now + 3)
            if self.locating_since is None:
                self.locating_since = now
            if not self.announced and now - self.locating_since >= 4:
                self.announced = True
                return "positioning"
            return None
        if self.pending and now >= self.ready_at:
            result, self.pending = self.pending, None
            return result
        return None


async def watch(samples, output="log", *, room_cycle=False):
    previous = None
    player = None
    delay = CleaningDelay()
    faults = FaultNotifications()
    try:
        async with (
            connect(on_error=faults.record) as (rpc, _),
            muted_session(rpc) if output == "boost" else nullcontext(),
        ):
            count = 0
            started = False
            last_report = 0
            if room_cycle:
                previous = await rpc("get_status")
                if (previous.get("state") != State.paused or previous.get("in_cleaning") != 3
                        or previous.get("error_code") != 0 or previous.get("dnd_enabled") != 0):
                    raise ValueError("Expected a paused room job outside quiet hours")
                print("Resume reply", await rpc("resume_segment_clean"), flush=True)
            while samples is None or count < samples:
                if count or room_cycle:
                    await asyncio.sleep(1 if delay.pending else 3)
                current = await rpc("get_status")
                clip = faults.recent(previous, current) or prompt(previous, current)
                if output == "boost":
                    clip = delay.select(current, clip, time.monotonic())
                if output == "boost" and not room_cycle:
                    changed = previous is None or any(current.get(k) != previous.get(k)
                                                      for k in ("state", "error_code", "in_cleaning", "is_locating"))
                    if changed or time.monotonic() - last_report >= 30:
                        last_report = time.monotonic()
                        level = await rpc("get_sound_volume")
                        print(time.strftime("%H:%M:%S"), "state", current["state"],
                              "mode", current.get("in_cleaning"), "error", current.get("error_code"),
                              "volume", level, "locating", current.get("is_locating"), "battery", current.get("battery"),
                              "clean seconds", current.get("clean_time"),
                              "area", current.get("clean_area"), flush=True)
                        if level != 0:
                            await volume(rpc, 0)
                if room_cycle:
                    state = current["state"]
                    if state != previous["state"] or time.monotonic() - last_report >= 60:
                        last_report = time.monotonic()
                        print(time.strftime("%H:%M:%S"), "State", state, "battery", current["battery"],
                              "seconds", current["clean_time"], "m²", current["clean_area"] / 1e6,
                              "error", current["error_code"], flush=True)
                    if state in CLEANING:
                        started = True
                elif count == 0:
                    print("Initial state", current.get("state"), flush=True)
                previous = current
                count += 1
                if player and player.returncode is None and (clip or current.get("dnd_enabled") != 0):
                    player.terminate()
                    await player.wait()
                if clip:
                    path = WAV / (clip + ".wav")
                    print(time.strftime("%H:%M:%S"), path.name, flush=True)
                    if output in ("robot", "boost"):
                        audio = encode_clip(path)
                        if output == "boost":
                            reply = await play_boosted(rpc, audio, expected=current,
                                                       positioning=clip == "positioning",
                                                       volume_level=server_config.load()["announcement_volume"])
                        else:
                            reply = await play(rpc, audio)
                        print("Roborock Voice Server", reply, flush=True)
                    elif output == "local":
                        player = await asyncio.create_subprocess_exec("aplay", "-q", str(path))
                if room_cycle:
                    if state in (State.charging, State.charging_complete):
                        await asyncio.sleep(3)
                        check = await rpc("get_status")
                        print("Dock check", check["state"], "battery", check["battery"], flush=True)
                        if check["state"] in (State.charging, State.charging_complete):
                            break
                    if current.get("error_code") or state in (State.error, State.charging_problem):
                        raise RuntimeError("Robot reported an error")
                    if state in (State.paused, State.idle) and not delay.pending and (started or count >= 5):
                        raise RuntimeError("Room job stopped before charging")
            if player and await player.wait():
                raise RuntimeError("Local player stopped or failed")
    finally:
        if player and player.returncode is None:
            player.terminate()
            await player.wait()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--samples", type=int, help="Stop after N status reads")
    outputs = parser.add_mutually_exclusive_group()
    outputs.add_argument("--play-local", dest="output", action="store_const", const="local",
                         help="Play on this computer using aplay")
    outputs.add_argument("--play-robot", dest="output", action="store_const", const="robot",
                         help="Send Finnish messages to the robot’s speaker on status changes")
    outputs.add_argument("--finnish-only", dest="output", action="store_const", const="boost",
                         help="Mute between Finnish clips, use configured volume, restore on exit")
    outputs.add_argument("--resume-room-until-docked", dest="output", action="store_const", const="cycle",
                         help="Resume a paused room job in Finnish-only mode and monitor until charging")
    args = parser.parse_args()
    if args.samples is not None and args.samples < 1:
        parser.error("--samples must be positive")
    cycle = args.output == "cycle"
    if cycle and args.samples is not None:
        parser.error("A full room cycle cannot be limited by --samples")
    try:
        asyncio.run(watch(args.samples, "boost" if cycle else args.output, room_cycle=cycle))
    except KeyboardInterrupt:
        pass
