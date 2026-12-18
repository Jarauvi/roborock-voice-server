"""Ropso voice service: REST API + optional event monitor over the local Roborock server.

Voice sets live under /opt/kotikallio/data/roborock/voice-sets/<set>/ with
clips/*.wav and events.json (event -> list of clip names, one is picked at random).
The active set is named in voice-sets/active.txt.

API (default http://0.0.0.0:8090):
  GET  /api/status                 robot status, volume, current sound pack, active set
  GET  /api/volume                 current speaker volume
  POST /api/volume  {"level": n}   set speaker volume 0-100
  GET  /api/sets                   list voice sets
  GET  /api/sets/active            active set name
  POST /api/sets/activate {"set": "name"}
  GET  /api/events                 event -> clips mapping of the active set
  POST /api/speak  {"clip": "findme.wav"}          play one clip (no volume management)
  POST /api/play   {"event": "home"}               boosted muted playback, random clip
  POST /api/play   {"clip": "pause.wav"}           boosted muted playback, exact clip

Monitor mode (foreground, Ctrl+C to stop, restores volume on exit):
  .venv/bin/python -u voice_service.py --monitor
"""
import argparse
import asyncio
import json
import random
import re
import secrets
import time
from pathlib import Path

from aiohttp import web

from ropso import connect, encode_clip, muted_session, play, play_boosted, volume
from prompts import CleaningDelay, FaultNotifications, prompt
from roborock.data.v1.v1_code_mappings import RoborockStateCode as State
import rooms
import tts
from map_events import Announcement, MapEventTracker

BASE = Path(__file__).resolve().parent
SETS_DIR = Path("/opt/kotikallio/data/roborock/voice-sets")
ACTIVE_FILE = SETS_DIR / "active.txt"
ROOM_NAMES_FILE = BASE / "room_names.json"
ROOM_AUDIO_FILE = BASE / "room_audio.json"


def load_room_name_overrides() -> dict:
    try:
        data = json.loads(ROOM_NAMES_FILE.read_text())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def current_map_id(status: dict) -> int | None:
    map_status = status.get("map_status")
    return (map_status >> 2) if isinstance(map_status, int) else None


def room_audio_clip(map_id, room_id) -> str | None:
    try:
        mapping = json.loads(ROOM_AUDIO_FILE.read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(mapping, dict):
        return None
    rooms = mapping.get(str(map_id), mapping.get("default", {}))
    if not isinstance(rooms, dict):
        return None
    clip = rooms.get(str(room_id))
    return clip if isinstance(clip, str) else None


def active_set_name() -> str:
    try:
        name = ACTIVE_FILE.read_text().strip()
    except OSError:
        name = ""
    if name and (SETS_DIR / name / "events.json").is_file():
        return name
    available = [p.name for p in SETS_DIR.iterdir() if p.is_dir()]
    if not available:
        raise web.HTTPNotFound(text="no voice sets found")
    return available[0]


def set_dir(name: str) -> Path:
    path = (SETS_DIR / name).resolve()
    if SETS_DIR.resolve() not in path.parents or not path.is_dir():
        raise web.HTTPNotFound(text=f"unknown voice set {name!r}")
    return path


def load_events(name: str) -> dict:
    return json.loads((set_dir(name) / "events.json").read_text())


def resolve_clip(name: str, event: str | None) -> tuple[Path, str]:
    """Return (path, event_key) for an exact clip or a random pick for an event."""
    active = active_set_name()
    clips = set_dir(active) / "clips"
    if event:
        options = load_events(active).get(event)
        if not options:
            raise web.HTTPBadRequest(text=f"event {event!r} not mapped in set {active!r}")
        clip = random.choice(options)
        return clips / clip, event
    if not clip_is_safe(name):
        raise web.HTTPBadRequest(text="clip must be a plain .wav filename")
    path = clips / name
    if not path.is_file():
        raise web.HTTPNotFound(text=f"clip {name!r} not in set {active!r}")
    return path, name


def clip_is_safe(name: str) -> bool:
    return name.endswith(".wav") and "/" not in name and "\\" not in name and ".." not in name


async def robot_status(rpc) -> dict:
    status, vol, sound = await asyncio.gather(
        rpc("get_status"), rpc("get_sound_volume"), rpc("get_current_sound"))
    return {"status": status, "volume": vol, "sound": sound, "set": active_set_name()}


async def handle_status(request):
    async with connect() as (rpc, _):
        return web.json_response(await robot_status(rpc))


async def handle_get_volume(request):
    async with connect() as (rpc, _):
        return web.json_response({"volume": await rpc("get_sound_volume")})


async def handle_set_volume(request):
    body = await request.json()
    level = body.get("level")
    if type(level) is not int or not 0 <= level <= 100:
        raise web.HTTPBadRequest(text="level must be an int 0-100")
    async with connect() as (rpc, _):
        await volume(rpc, level)
        return web.json_response({"volume": level})


async def handle_list_sets(request):
    sets = sorted(p.name for p in SETS_DIR.iterdir() if p.is_dir())
    return web.json_response({"sets": sets, "active": active_set_name()})


async def handle_active_set(request):
    return web.json_response({"active": active_set_name()})


async def handle_activate_set(request):
    body = await request.json()
    name = body.get("set")
    if not isinstance(name, str) or not (SETS_DIR / name).is_dir():
        raise web.HTTPBadRequest(text="unknown set")
    ACTIVE_FILE.write_text(name + "\n")
    return web.json_response({"active": name})


async def handle_events(request):
    name = active_set_name()
    raw = rooms.load_events_raw(name)
    events = {ev: rooms._normalize_entry(e) for ev, e in raw.items()}
    texts = {}
    meta_file = set_dir(name) / "clips.json"
    if meta_file.is_file():
        texts = {k: v.get("text", "") for k, v in json.loads(meta_file.read_text()).items()}
    for ev, entry in events.items():
        entry["audio"] = [{"file": c, "text": texts.get(c, "")} for c in entry["audio"]]
    return web.json_response({"set": name, "events": events})


async def handle_update_event(request):
    event = request.match_info["event"]
    body = await request.json()
    entry = rooms.update_event(event, body)
    return web.json_response({"set": active_set_name(), "event": event, "entry": entry})


async def handle_rooms(request):
    async with connect() as (rpc, _):
        status = await rpc("get_status")
        maps = await rpc("get_multi_maps_list")
    map_id = current_map_id(status)
    names = MapEventTracker.room_names(maps, map_id, load_room_name_overrides())
    rooms = [{"id": room_id, "name": name,
              "clip": room_audio_clip(map_id, room_id)}
             for room_id, name in sorted(names.items())]
    return web.json_response({"map_id": map_id, "rooms": rooms,
                              "overrides_file": str(ROOM_NAMES_FILE),
                              "audio_file": str(ROOM_AUDIO_FILE)})


async def handle_speak(request):
    body = await request.json()
    clip = body.get("clip")
    if not isinstance(clip, str):
        raise web.HTTPBadRequest(text="clip required")
    path, _ = resolve_clip(clip, body.get("event"))
    audio = encode_clip(path)
    async with connect() as (rpc, _):
        reply = await play(rpc, audio)
    return web.json_response({"reply": reply, "clip": path.name, "set": active_set_name()})


async def play_resolved(rpc, resolved: dict, current: dict):
    """Play a unified resolution {kind: audio|text|ai}: clip, TTS text, or AI-generated text."""
    import tempfile
    if resolved["kind"] == "audio":
        path = set_dir(resolved["set"]) / "clips" / resolved["file"]
        audio = encode_clip(path)
        label = path.name
    elif resolved["kind"] in ("text", "ai"):
        engine = resolved.get("tts") or {"engine": "none"}
        text = resolved.get("text")
        if resolved["kind"] == "ai" or (not text and engine.get("engine") == "ai"):
            text = tts.generate_text(resolved["event"], json.dumps(resolved.get("context", {}),
                                                                ensure_ascii=False), engine)
        render_engine = engine if engine.get("engine") != "ai" else {
            **engine, "engine": engine.get("render_engine", "piper-local")}
        wav_bytes = tts.render_text(text, render_engine)
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
            f.write(wav_bytes)
            tmp = f.name
        audio = encode_clip(Path(tmp))
        label = f"tts:{text[:48]}"
    else:
        return "skipped: nothing mapped", None
    reply = await play_boosted(rpc, audio, expected=current,
                               positioning=resolved.get("event") == "positioning")
    return reply, label


async def handle_play(request):
    """Boosted playback: mute, play at 100, wait out the clip, mute again.
    Events resolve via the unified {audio, texts, tts} mapping."""
    body = await request.json()
    if not isinstance(body.get("clip"), str) and not isinstance(body.get("event"), str):
        raise web.HTTPBadRequest(text="clip or event required")
    if body.get("event"):
        resolved = rooms.resolve_event_announcement(body["event"],
                                                    context=body.get("context"))
    else:
        resolved = {"kind": "audio", "file": body["clip"], "set": active_set_name(),
                    "event": body.get("event")}
        if not clip_is_safe(resolved["file"]):
            raise web.HTTPBadRequest(text="clip must be a plain .wav filename")
        if not (set_dir(resolved["set"]) / "clips" / resolved["file"]).is_file():
            raise web.HTTPNotFound(text=f"clip {resolved['file']!r} not in set {resolved['set']!r}")
    async with connect() as (rpc, _):
        status = await rpc("get_status")
        if status.get("dnd_enabled") != 0:
            return web.json_response({"reply": "skipped", "reason": "quiet hours",
                                      "event": resolved.get("event"), "set": resolved["set"]})
        reply, label = await play_resolved(rpc, resolved, status)
    return web.json_response({"reply": reply, "clip": label, "event": resolved.get("event"),
                              "set": resolved["set"]})


async def handle_get_rooms(request):
    name = active_set_name()
    return web.json_response({"set": name, "config": rooms.load_rooms(name)})


async def handle_update_room(request):
    room_id = int(request.match_info["room_id"])
    body = await request.json()
    entry = rooms.update_room(room_id, body)
    return web.json_response({"set": active_set_name(), "room": entry})


async def handle_announce(request):
    """Voice an announcement for a room: pre-recorded clip, prewritten text
    via TTS, or AI-generated text via TTS — resolved from the set's rooms.json."""
    body = await request.json()
    room_id = body.get("room_id")
    event = body.get("event", "room_entered")
    if room_id is None:
        raise web.HTTPBadRequest(text="room_id required")
    room_id = int(room_id)
    resolved = rooms.resolve_room_announcement(room_id, event)
    if resolved["kind"] == "none" and body.get("text"):
        resolved = {**resolved, "kind": "text", "text": body["text"],
                    "tts": body.get("tts") or rooms.load_rooms()["default_tts"]}
    if resolved["kind"] == "none":
        return web.json_response({"reply": "skipped", "reason": "no audio or texts for room",
                                   "room": resolved})
    async with connect() as (rpc, _):
        status = await rpc("get_status")
        if status.get("dnd_enabled") != 0:
            return web.json_response({"reply": "skipped", "reason": "quiet hours", "room": resolved})
        if resolved["kind"] == "audio":
            path = set_dir(active_set_name()) / "clips" / resolved["file"]
            audio = encode_clip(path)
        else:
            text = resolved["text"]
            engine = resolved.get("tts") or {"engine": "none"}
            if engine.get("engine") == "ai" and not resolved.get("text_generated"):
                text = tts.generate_text(event, resolved["room_name"], engine)
                resolved["text_generated"] = text
            wav_bytes = tts.render_text(text, {**engine, "engine": engine.get("render_engine", "piper-local")}
                                         if engine.get("engine") == "ai" else engine)
            import tempfile
            with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
                f.write(wav_bytes)
                tmp = f.name
            audio = encode_clip(Path(tmp))
        reply = await play_boosted(rpc, audio, expected=status)
    return web.json_response({"reply": reply, "room": resolved, "set": active_set_name()})


async def monitor():
    """Monitor robot status and map; emit semantic events through the voice layer."""
    previous = None
    delay = CleaningDelay()
    faults = FaultNotifications()
    map_events = MapEventTracker()
    maps_response = None
    last_map_poll = 0.0
    last_maps_poll = 0.0
    last_status_log = None
    async with connect(on_error=faults.record) as (rpc, _), muted_session(rpc):
        print(time.strftime("%H:%M:%S"), "monitor started, set", active_set_name(), flush=True)
        while True:
            await asyncio.sleep(1 if delay.pending else 3)
            current = await rpc("get_status")
            status_signature = (current.get("state"), current.get("error_code"),
                                current.get("dnd_enabled"))
            if status_signature != last_status_log:
                print(time.strftime("%H:%M:%S"), "status", status_signature, flush=True)
                last_status_log = status_signature
            event = faults.recent(previous, current) or prompt(previous, current)
            event = delay.select(current, event, time.monotonic())
            level = await rpc("get_sound_volume")
            if level != 0 and not delay.pending:
                await volume(rpc, 0)
            previous = current
            if event:
                try:
                    await deliver_announcement(rpc, Announcement(event, "", {}), current)
                except Exception as exc:
                    print(time.strftime("%H:%M:%S"), f"event {event} failed: {exc}", flush=True)

            now = time.monotonic()
            if current.get("state") in (State.cleaning, State.spot_cleaning, State.zoned_cleaning,
                                         State.segment_cleaning) and now - last_map_poll >= 15:
                last_map_poll = now
                try:
                    if maps_response is None or now - last_maps_poll >= 300:
                        maps_response = await rpc("get_multi_maps_list")
                        last_maps_poll = now
                    map_id = current_map_id(current)
                    map_bytes = await rpc("get_map_v1")
                    for announcement in map_events.update(
                            map_bytes, map_id=map_id,
                            room_names=map_events.room_names(
                                maps_response, map_id, load_room_name_overrides())):
                        await deliver_announcement(rpc, announcement, current)
                except Exception as exc:
                    print(time.strftime("%H:%M:%S"), f"map monitor failed: {exc}", flush=True)


async def deliver_announcement(rpc, announcement: Announcement, current: dict):
    """Dispatch meaning-first announcements through the unified audio/text/TTS resolver."""
    if announcement.event == "room_entered":
        room_id = announcement.data.get("room_id")
        resolved = rooms.resolve_room_announcement(room_id, "room_entered")
        if resolved["kind"] == "none" and announcement.text:
            resolved = {**resolved, "kind": "text", "text": announcement.text,
                        "tts": rooms.load_rooms().get("default_tts") or {"engine": "none"}}
    else:
        alt_keys = None
        if announcement.event == "obstacle_detected":
            from vacuum_map_parser_roborock.map_data_parser import RoborockMapDataParser
            otype = announcement.data.get("type")
            keys = []
            if isinstance(otype, int):
                keys.append(f"obstacle_detected_type_{otype}")
                official = RoborockMapDataParser.KNOWN_OBSTACLE_TYPES.get(otype)
                if official:
                    keys.append("obstacle_detected_" + re.sub(r"[^a-z0-9]+", "_", official.lower()).strip("_"))
            keys.append("obstacle_detected")
            alt_keys = keys
        resolved = rooms.resolve_event_announcement(
            announcement.event, context={**announcement.data, "text": announcement.text},
            alt_keys=alt_keys)
        # Semantic detections (obstacle_detected etc.) carry their own sentence;
        # prefer it over a random prewritten text unless an audio clip is mapped.
        if announcement.text and resolved["kind"] != "audio":
            resolved = {**resolved, "kind": "text", "text": announcement.text,
                        "tts": resolved.get("tts") or rooms.load_rooms().get("default_tts")
                        or {"engine": "none"}}
    print(time.strftime("%H:%M:%S"), f"event {announcement.event} -> {resolved['kind']}", flush=True)
    try:
        reply, label = await play_resolved(rpc, resolved, current)
        print(time.strftime("%H:%M:%S"), "reply", reply, label, flush=True)
    except Exception as exc:
        print(time.strftime("%H:%M:%S"), f"event {announcement.event} failed: {exc}", flush=True)


def make_app() -> web.Application:
    app = web.Application()
    app.router.add_get("/api/status", handle_status)
    app.router.add_get("/api/volume", handle_get_volume)
    app.router.add_post("/api/volume", handle_set_volume)
    app.router.add_get("/api/sets", handle_list_sets)
    app.router.add_get("/api/sets/active", handle_active_set)
    app.router.add_post("/api/sets/activate", handle_activate_set)
    app.router.add_get("/api/events", handle_events)
    app.router.add_put("/api/events/{event}", handle_update_event)
    app.router.add_get("/api/rooms", handle_rooms)
    app.router.add_post("/api/speak", handle_speak)
    app.router.add_post("/api/play", handle_play)
    app.router.add_get("/api/rooms", handle_get_rooms)
    app.router.add_put("/api/rooms/{room_id}", handle_update_room)
    app.router.add_post("/api/announce", handle_announce)
    return app


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8090)
    parser.add_argument("--monitor", action="store_true", help="run the event monitor instead of the API")
    args = parser.parse_args()
    if args.monitor:
        try:
            asyncio.run(asyncio.wait_for(monitor(), None))
        except KeyboardInterrupt:
            pass
    else:
        web.run_app(make_app(), host=args.host, port=args.port, print=None)
