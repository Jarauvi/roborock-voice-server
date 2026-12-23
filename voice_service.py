"""Roborock Voice Server: REST API + event monitor over local-server or cloud MQTT.

Voice sets live under ./voice-sets/<set>/ by default, configurable with
ROBOROCK_VOICE_SETS_DIR, with
clips/*.wav, events.json, and rooms.json. Event and room entries resolve to a
recorded clip, prewritten text + TTS, or AI-generated text + TTS.

API (default http://0.0.0.0:8090):
  GET  /api/status                 robot status, volume, current sound pack, active set
  GET  /api/volume                 current speaker volume
  POST /api/volume  {"level": n}   set speaker volume 0-100
  GET  /api/sets                   list voice sets
  GET  /api/sets/active            active set name
  POST /api/sets/activate {"set": "name"}
  GET  /api/events                 event outputs for the active set
  GET  /api/rooms                  room names and event outputs for the active set
  GET  /api/map/rooms              room IDs/names exposed by the robot's map
  POST /api/resolve                resolve output and fallbacks without playing audio
  POST /api/preview                render/download WAV without robot I/O
  POST /api/speak  {"clip": "findme.wav"}          play one clip (no volume management)
  POST /api/play   {"event": "home"}               boosted muted event playback
  POST /api/play   {"clip": "pause.wav"}           boosted muted playback, exact clip

Monitor mode (foreground, Ctrl+C to stop, restores volume on exit):
  .venv/bin/python -u voice_service.py --monitor
"""
import argparse
import asyncio
import json
import re
import secrets
import time
from collections import deque
from pathlib import Path
from urllib.parse import quote

from aiohttp import web

from roborock_voice_server import connect, encode_clip, clip_seconds, muted_session, play, play_boosted, volume
from prompts import CleaningDelay, FaultNotifications, prompt
from roborock.data.v1.v1_code_mappings import RoborockStateCode as State
from audio_selection import AudioClipCycler
import rooms
import tts
import optional_events
from map_events import Announcement, MapEventTracker
from optional_events import OptionalStatusEvents
import server_config

SETS_DIR = rooms.SETS_DIR
ACTIVE_FILE = SETS_DIR / "active.txt"
MAX_PENDING_OPTIONAL = 8
MAP_POLLING_STATES = frozenset({
    State.cleaning, State.spot_cleaning, State.zoned_cleaning,
    State.segment_cleaning, State.going_to_target,
})


def enqueue_optional(queue, announcement):
    """Coalesce repeatable telemetry and bound the low-priority backlog."""
    if announcement.event == "cleaning_power_changed":
        for item in tuple(queue):
            if item.event == announcement.event:
                queue.remove(item)
    signature = (announcement.event, json.dumps(announcement.data, sort_keys=True, default=str))
    if any((item.event, json.dumps(item.data, sort_keys=True, default=str)) == signature
           for item in queue):
        return
    if queue.maxlen is not None and len(queue) == queue.maxlen:
        dropped = queue[0]
        print(time.strftime("%H:%M:%S"), "dropping queued optional event", dropped.event, flush=True)
    queue.append(announcement)


def map_announcement_allowed(state, event):
    """Pin & Go reports newly detected objects, not room-progress events."""
    return state != State.going_to_target or event == "obstacle_detected"


def remember_monitor_event(memory, optional_config, event, context=None, location=None):
    idle_config = optional_config.get("idle_monologue", {}) if isinstance(optional_config, dict) else {}
    if idle_config.get("remember_events") is not True:
        return
    try:
        memory.record(event, context or {}, location=location,
                      retention_days=idle_config.get("memory_days", 7))
    except Exception as exc:
        print(time.strftime("%H:%M:%S"), f"event memory write failed: {exc}", flush=True)


def current_map_id(status: dict) -> int | None:
    map_status = status.get("map_status")
    return (map_status >> 2) if isinstance(map_status, int) else None


def active_set_name() -> str:
    try:
        return rooms.active_set_name()
    except FileNotFoundError as exc:
        raise web.HTTPNotFound(text=str(exc)) from exc


def set_dir(name: str) -> Path:
    try:
        return rooms.set_dir(name)
    except FileNotFoundError as exc:
        raise web.HTTPNotFound(text=str(exc)) from exc


def load_events(name: str) -> dict:
    return rooms.load_events_raw(name)


def resolve_clip(name: str, event: str | None) -> tuple[Path, str]:
    """Return (path, event_key) for an exact clip or a random pick for an event."""
    active = active_set_name()
    clips = set_dir(active) / "clips"
    if event:
        resolved = rooms.resolve_event_announcement(event, name=active)
        if resolved["kind"] != "audio":
            raise web.HTTPBadRequest(text=f"event {event!r} has no audio clip in set {active!r}")
        clip = resolved["file"]
        return clips / clip, event
    if not clip_is_safe(name):
        raise web.HTTPBadRequest(text="clip must be a plain .wav filename")
    path = clips / name
    if not path.is_file():
        raise web.HTTPNotFound(text=f"clip {name!r} not in set {active!r}")
    return path, name


def clip_is_safe(name: str) -> bool:
    return name.endswith(".wav") and "/" not in name and "\\" not in name and ".." not in name


def redact_secrets(value):
    if isinstance(value, dict):
        return {key: ("<configured>" if key.lower() in {"key", "api_key", "token"} and item
                      else redact_secrets(item))
                for key, item in value.items()}
    if isinstance(value, list):
        return [redact_secrets(item) for item in value]
    return value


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
    events = json.loads(json.dumps(raw))
    texts = {}
    meta_file = set_dir(name) / "clips.json"
    if meta_file.is_file():
        texts = {k: v.get("text", "") for k, v in json.loads(meta_file.read_text()).items()}
    def add_audio_texts(entry):
        if not isinstance(entry, dict):
            return
        entry["audio_files"] = [{"file": c, "text": texts.get(c, "")}
                                for c in entry.get("audio", [])]

    for entry in events.values():
        if isinstance(entry, dict) and ("default" in entry or "by_type" in entry):
            add_audio_texts(entry.get("default"))
            for variant in entry.get("by_type", {}).values():
                add_audio_texts(variant)
        else:
            add_audio_texts(entry)
    return web.json_response({"set": name, "events": redact_secrets(events)})


async def handle_update_event(request):
    event = request.match_info["event"]
    body = await request.json()
    entry = rooms.update_event(event, body)
    return web.json_response({"set": active_set_name(), "event": event,
                              "entry": redact_secrets(entry)})


def resolve_request(event: str, context: dict | None = None, room_id=None,
                    excluded_audio: set[str] | None = None, audio_selector=None) -> dict:
    context = dict(context or {})
    if event.startswith("error") and event[5:].isdigit():
        context.setdefault("error_code", int(event[5:]))
    alt_keys = []
    if event == "maintenance_status":
        component = context.get("component")
        threshold = context.get("threshold")
        if (isinstance(component, str) and isinstance(threshold, (int, float))
                and not isinstance(threshold, bool)):
            threshold_key = f"{threshold:g}".replace(".", "_")
            alt_keys.append(f"maintenance_status_{component}_{threshold_key}pct")
    if event == "obstacle_detected":
        from vacuum_map_parser_roborock.map_data_parser import RoborockMapDataParser
        obstacle_type = context.get("type")
        if isinstance(obstacle_type, int):
            alt_keys.append(f"type_{obstacle_type}")
            description = RoborockMapDataParser.KNOWN_OBSTACLE_TYPES.get(obstacle_type)
            if description:
                alt_keys.append(re.sub(r"[^a-z0-9]+", "_", description.lower()).strip("_"))
    if room_id is not None:
        alt_keys.insert(0, f"{event}_{room_id}")
    return rooms.resolve_announcement(event, context=context, room_id=room_id,
                                     alt_keys=alt_keys, excluded_audio=excluded_audio,
                                     audio_selector=audio_selector)


def idle_monologue_context(memory_text: str, location: dict | None) -> dict:
    """Provide remembered events and the latest map location to idle speech."""
    context = {"recent_memories": memory_text}
    if isinstance(location, dict):
        for key in ("map_id", "x", "y", "room_id", "room_name"):
            if location.get(key) is not None:
                context[key] = location[key]
    return context


async def handle_rooms(request):
    name = active_set_name()
    return web.json_response({"set": name, "config": redact_secrets(rooms.load_rooms(name))})


async def handle_map_rooms(request):
    async with connect() as (rpc, _):
        status = await rpc("get_status")
        maps = await rpc("get_multi_maps_list")
    map_id = current_map_id(status)
    names = MapEventTracker.room_names(maps, map_id)
    return web.json_response({"map_id": map_id,
                              "rooms": [{"id": room_id, "name": name}
                                        for room_id, name in sorted(names.items())]})


async def handle_resolve(request):
    """Resolve an event to a plan without connecting to or playing on the robot."""
    body = await request.json()
    event = body.get("event")
    context = body.get("context", {})
    room_id = body.get("room_id")
    if not isinstance(event, str) or not event:
        raise web.HTTPBadRequest(text="event required")
    if not isinstance(context, dict):
        raise web.HTTPBadRequest(text="context must be an object")
    if room_id is not None:
        try:
            room_id = int(room_id)
        except (TypeError, ValueError):
            raise web.HTTPBadRequest(text="room_id must be an integer") from None
    return web.json_response(redact_secrets(resolve_request(event, context, room_id)))


def preview_plan(body):
    """Resolve an event, clip, or supplied text for TTS preview without robot I/O."""
    if "tts" in body:
        raise web.HTTPBadRequest(text="configure the TTS renderer in rooms.json before previewing")
    event = body.get("event")
    context = body.get("context", {})
    room_id = body.get("room_id")
    if not isinstance(context, dict):
        raise web.HTTPBadRequest(text="context must be an object")
    if room_id is not None:
        try:
            room_id = int(room_id)
        except (TypeError, ValueError):
            raise web.HTTPBadRequest(text="room_id must be an integer") from None

    if isinstance(event, str) and event:
        resolved = resolve_request(event, context, room_id)
    elif isinstance(body.get("clip"), str):
        clip = body["clip"]
        if not clip_is_safe(clip):
            raise web.HTTPBadRequest(text="clip must be a plain .wav filename")
        name = active_set_name()
        if not (set_dir(name) / "clips" / clip).is_file():
            raise web.HTTPNotFound(text=f"clip {clip!r} not in set {name!r}")
        resolved = {"kind": "audio", "file": clip, "set": name, "event": "preview"}
    elif isinstance(body.get("text"), str) and body["text"].strip():
        tts_config = rooms.load_settings().get("speech") or rooms.DEFAULT_TTS
        resolved = {
            "kind": "text", "text": body["text"], "event": "preview",
            "context": context, "set": active_set_name(),
            "tts": tts_config,
        }
    else:
        raise web.HTTPBadRequest(text="event, clip, or non-empty text required")

    if "text" in body and isinstance(event, str) and isinstance(body["text"], str):
        if not body["text"].strip():
            raise web.HTTPBadRequest(text="text must not be empty")
        tts_config = resolved.get("tts")
        if not isinstance(tts_config, dict):
            raise web.HTTPBadRequest(text="tts must be an object")
        resolved = {**resolved, "kind": "text", "text": body["text"], "tts": tts_config}
    return resolved


async def render_text_wav(resolved):
    engine = resolved.get("tts") or {"engine": "none"}
    if engine.get("engine") in (None, "none"):
        return None, None
    text = resolved.get("text")
    if resolved["kind"] == "ai":
        ai_config = dict(resolved.get("ai") or {"engine": "none"})
        if ai_config.get("engine") in (None, "none"):
            return None, None
        if resolved.get("ai_prompt"):
            ai_config["prompt_template"] = resolved["ai_prompt"]
        text = await asyncio.to_thread(
            tts.generate_text, resolved["event"], resolved.get("context", {}), ai_config)
    wav_bytes = await asyncio.to_thread(tts.render_text, text, engine)
    if not wav_bytes.startswith(b"RIFF") or wav_bytes[8:12] != b"WAVE":
        raise ValueError("TTS engine did not return WAV audio")
    return wav_bytes, text


def output_candidates(resolved):
    primary = {key: value for key, value in resolved.items() if key != "fallbacks"}
    return [primary, *(resolved.get("fallbacks") or [])]


async def candidate_wav(candidate):
    if candidate["kind"] == "audio":
        path = set_dir(candidate["set"]) / "clips" / candidate["file"]
        return path.read_bytes(), None
    return await render_text_wav(candidate)


async def handle_preview(request):
    """Generate or retrieve a WAV preview without connecting to the robot."""
    body = await request.json()
    if not isinstance(body, dict):
        raise web.HTTPBadRequest(text="request body must be an object")
    resolved = preview_plan(body)
    text = None
    if resolved["kind"] == "none":
        raise web.HTTPBadRequest(text="event has no configured audio or text output")
    failures = []
    for candidate in output_candidates(resolved):
        try:
            wav_bytes, text = await candidate_wav(candidate)
            if wav_bytes is None:
                raise ValueError("no TTS renderer or AI generator configured")
            resolved = candidate
            break
        except Exception as exc:
            failures.append(exc)
            if len(failures) < len(output_candidates(resolved)):
                print(time.strftime("%H:%M:%S"), "preview output failed; trying fallback",
                      candidate["kind"], type(exc).__name__, flush=True)
    else:
        raise failures[-1]
    headers = {
        "X-Roborock-Voice-Event": quote(str(resolved.get("event", "preview")), safe=""),
        "X-Roborock-Voice-Output": resolved["kind"],
        "Content-Disposition": 'inline; filename="roborock-voice-preview.wav"',
    }
    if text is not None:
        headers["X-Roborock-Voice-Text"] = quote(text, safe="")
    return web.Response(body=wav_bytes, content_type="audio/wav", headers=headers)


async def handle_speak(request):
    body = await request.json()
    clip = body.get("clip")
    if not isinstance(clip, str):
        raise web.HTTPBadRequest(text="clip required")
    path, _ = resolve_clip(clip, body.get("event"))
    audio = encode_clip(path)
    async with connect() as (rpc, _):
        async with server_config.playback_lock():
            reply = await play(rpc, audio)
            await asyncio.sleep(clip_seconds(audio) + 0.35)
    return web.json_response({"reply": reply, "clip": path.name, "set": active_set_name()})


async def prepare_resolved(resolved: dict):
    """Render and encode speech output before robot playback."""
    import tempfile
    if resolved["kind"] == "none":
        return None, None
    failures = []
    candidates = output_candidates(resolved)
    for index, candidate in enumerate(candidates):
        try:
            wav_bytes, text = await candidate_wav(candidate)
            if wav_bytes is None:
                raise ValueError("no TTS renderer or AI generator configured")
            with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
                f.write(wav_bytes)
                tmp = f.name
            try:
                audio = await asyncio.to_thread(encode_clip, Path(tmp))
            finally:
                Path(tmp).unlink(missing_ok=True)
            label = (candidate["file"] if candidate["kind"] == "audio"
                     else f"tts:{text[:48]}")
            return audio, label
        except Exception as exc:
            failures.append(exc)
            if index + 1 < len(candidates):
                print(time.strftime("%H:%M:%S"), "announcement output failed; trying fallback",
                      candidate["kind"], type(exc).__name__, flush=True)
    raise failures[-1]


async def play_prepared(rpc, prepared, resolved: dict, current: dict):
    """Play an already-rendered output, checking status and quiet hours first."""
    audio, label = prepared
    if audio is None:
        return "skipped: no output configured", None
    async with server_config.playback_lock():
        reply = await play_boosted(
            rpc, audio, expected=current,
            positioning=resolved.get("event") == "positioning",
            volume_level=server_config.load()["announcement_volume"],
        )
    return reply, label


async def play_resolved(rpc, resolved: dict, current: dict):
    """Render the selected output or fallback, then play it once."""
    prepared = await prepare_resolved(resolved)
    return await play_prepared(rpc, prepared, resolved, current)


async def handle_play(request):
    """Boosted playback: mute, play at the configured level, then mute again.
    Events resolve via the unified {audio, tts, ai} mapping."""
    body = await request.json()
    if not isinstance(body.get("clip"), str) and not isinstance(body.get("event"), str):
        raise web.HTTPBadRequest(text="clip or event required")
    if body.get("event"):
        resolved = resolve_request(body["event"], body.get("context"), body.get("room_id"))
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


async def handle_update_room(request):
    room_id = int(request.match_info["room_id"])
    body = await request.json()
    entry = rooms.update_room(room_id, body)
    return web.json_response({"set": active_set_name(), "room": redact_secrets(entry)})


async def handle_announce(request):
    """Resolve a semantic event and play its selected output or fallback."""
    body = await request.json()
    room_id = body.get("room_id")
    event = body.get("event", "room_entered")
    if not isinstance(event, str):
        raise web.HTTPBadRequest(text="event must be a string")
    context = body.get("context", {})
    if not isinstance(context, dict):
        raise web.HTTPBadRequest(text="context must be an object")
    if body.get("text"):
        resolved = resolve_request(event, context, room_id)
        resolved = {**resolved, "kind": "text", "text": body["text"],
                    "tts": body.get("tts") or resolved.get("tts")}
    else:
        resolved = resolve_request(event, context, room_id)
    if resolved["kind"] == "none":
        return web.json_response({"reply": "skipped", "reason": "no output configured",
                                  "announcement": redact_secrets(resolved)})
    async with connect() as (rpc, _):
        status = await rpc("get_status")
        if status.get("dnd_enabled") != 0:
            return web.json_response({"reply": "skipped", "reason": "quiet hours",
                                      "announcement": redact_secrets(resolved)})
        reply, label = await play_resolved(rpc, resolved, status)
    return web.json_response({"reply": reply, "output": label,
                              "announcement": redact_secrets(resolved), "set": active_set_name()})


async def monitor():
    """Monitor robot status and map; emit semantic events through the voice layer."""
    previous = None
    delay = CleaningDelay()
    faults = FaultNotifications()
    map_events = MapEventTracker()
    optional_status = OptionalStatusEvents()
    idle_monologues = optional_events.IdleMonologueScheduler()
    maintenance_tracker = optional_events.ConsumableMaintenanceTracker()
    audio_cycler = AudioClipCycler()
    recent_memory = optional_events.RecentEventMemory()
    pending_optional = deque(maxlen=MAX_PENDING_OPTIONAL)
    maps_response = None
    last_map_poll = 0.0
    last_maps_poll = 0.0
    last_maintenance_poll = 0.0
    last_status_log = None
    latest_location = {}
    prepared_events = {}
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
            try:
                optional_config = optional_events.load_config()
            except Exception as exc:
                print(time.strftime("%H:%M:%S"), f"optional event config failed: {exc}", flush=True)
                optional_config = {}
            now = time.monotonic()
            idle_ready = idle_monologues.ready(current, optional_config, now)
            triggered_event = faults.recent(previous, current) or prompt(previous, current)
            # When opted in, use a dedicated docked phrase in place of the
            # ordinary charging announcement for the same state transition.
            if triggered_event == "charging" and optional_config.get("docked") is True:
                triggered_event = "docked"
            if triggered_event:
                try:
                    resolved = resolve_request(triggered_event,
                                               audio_selector=audio_cycler.choose)
                    old = prepared_events.pop(triggered_event, None)
                    if old:
                        old[1].cancel()
                    prepared_events[triggered_event] = (
                        resolved, asyncio.create_task(prepare_resolved(resolved)))
                except Exception as exc:
                    print(time.strftime("%H:%M:%S"),
                          f"event {triggered_event} preparation failed: {exc}", flush=True)
            event = delay.select(current, triggered_event, now)
            keep_prepared = {item for item in (delay.pending, event) if item}
            for prepared_event in list(prepared_events):
                if prepared_event not in keep_prepared:
                    _, task = prepared_events.pop(prepared_event)
                    task.cancel()
            pending_optional = deque(
                (announcement for announcement in pending_optional
                 if optional_status.enabled(announcement.event, optional_config)),
                maxlen=MAX_PENDING_OPTIONAL,
            )
            if current.get("dnd_enabled") != 0:
                pending_optional.clear()
            else:
                for optional_name, context in optional_status.select(previous, current, optional_config):
                    enqueue_optional(pending_optional, Announcement(optional_name, "", context))
                maintenance_config = optional_config.get("maintenance", {})
                if (maintenance_config.get("enabled") is True
                        and now - last_maintenance_poll >= 300):
                    last_maintenance_poll = now
                    try:
                        consumable = await rpc("get_consumable")
                        for optional_name, context in maintenance_tracker.update(
                                consumable, maintenance_config.get("thresholds", {})):
                            enqueue_optional(pending_optional,
                                             Announcement(optional_name, "", context))
                    except Exception as exc:
                        print(time.strftime("%H:%M:%S"),
                              f"maintenance status poll failed: {exc}", flush=True)
            level = await rpc("get_sound_volume")
            if level != 0 and not delay.pending:
                await volume(rpc, 0)
            previous = current
            if event:
                context = {"error_code": current.get("error_code"),
                           "battery": current.get("battery")}
                remember_monitor_event(recent_memory, optional_config, event, context,
                                       latest_location)
                prepared_event = prepared_events.pop(event, None)
                try:
                    if prepared_event:
                        resolved, task = prepared_event
                        prepared = await task
                        reply, label = await play_prepared(rpc, prepared, resolved, current)
                        print(time.strftime("%H:%M:%S"), "reply", reply, label, flush=True)
                    else:
                        await deliver_announcement(rpc, Announcement(event, "", {}), current,
                                                   audio_selector=audio_cycler.choose)
                except Exception as exc:
                    print(time.strftime("%H:%M:%S"), f"event {event} failed: {exc}", flush=True)
            elif pending_optional and not delay.pending:
                announcement = pending_optional.popleft()
                remember_monitor_event(recent_memory, optional_config, announcement.event,
                                       announcement.data, latest_location)
                try:
                    await deliver_announcement(rpc, announcement, current,
                                               audio_selector=audio_cycler.choose)
                except Exception as exc:
                    print(time.strftime("%H:%M:%S"),
                          f"event {announcement.event} failed: {exc}", flush=True)

            elif (idle_ready and not delay.pending and current.get("dnd_enabled") == 0
                  and now - last_map_poll < 15):
                try:
                    idle_config = optional_config.get("idle_monologue", {})
                    try:
                        memory_text = (recent_memory.summary(
                            idle_config.get("memory_days", 7),
                            location=latest_location,
                            proximity_radius=idle_config.get("proximity_radius", 1000),
                        ) if idle_config.get("remember_events") is True
                            else "Recent event memory is disabled.")
                    except Exception as exc:
                        print(time.strftime("%H:%M:%S"), f"event memory read failed: {exc}", flush=True)
                        memory_text = "Recent event memory is unavailable."
                    used_audio = await deliver_announcement(
                        rpc, Announcement("idle_monologue", "",
                                          idle_monologue_context(memory_text, latest_location)),
                        current, excluded_audio=idle_monologues.used_audio,
                        audio_selector=audio_cycler.choose)
                    idle_monologues.announced(optional_config, time.monotonic(), used_audio)
                except Exception as exc:
                    print(time.strftime("%H:%M:%S"), f"idle monologue failed: {exc}", flush=True)

            if current.get("state") in MAP_POLLING_STATES and now - last_map_poll >= 15:
                last_map_poll = now
                try:
                    if maps_response is None or now - last_maps_poll >= 300:
                        maps_response = await rpc("get_multi_maps_list")
                        last_maps_poll = now
                    map_id = current_map_id(current)
                    map_bytes = await rpc("get_map_v1")
                    room_names = MapEventTracker.room_names(maps_response, map_id)
                    set_rooms = rooms.load_rooms().get("rooms", {})
                    for room_key, room_entry in set_rooms.items():
                        if room_entry.get("name"):
                            try:
                                room_names[int(room_key)] = room_entry["name"]
                            except (TypeError, ValueError):
                                continue
                    map_announcements = map_events.update(
                        map_bytes, map_id=map_id, room_names=room_names,
                        room_cleaning=current.get("state") == State.segment_cleaning,
                        obstacle_duplicate_radius=optional_config.get(
                            "obstacle_duplicate_radius", 500))
                    latest_location = map_events.location or latest_location
                    for announcement in map_announcements:
                        if not map_announcement_allowed(current.get("state"), announcement.event):
                            continue
                        minimum = optional_config.get("obstacle_min_confidence", 0)
                        confidence = announcement.data.get("confidence")
                        if (announcement.event == "obstacle_detected" and minimum > 0
                                and (not isinstance(confidence, (int, float))
                                     or confidence < minimum)):
                            print(time.strftime("%H:%M:%S"), "skipping low-confidence obstacle",
                                  confidence, "<", minimum, flush=True)
                            continue
                        remember_monitor_event(recent_memory, optional_config,
                                               announcement.event, announcement.data,
                                               latest_location)
                        await deliver_announcement(rpc, announcement, current,
                                                   audio_selector=audio_cycler.choose)
                except Exception as exc:
                    print(time.strftime("%H:%M:%S"), f"map monitor failed: {exc}", flush=True)


async def deliver_announcement(rpc, announcement: Announcement, current: dict,
                               excluded_audio: set[str] | None = None,
                               audio_selector=None):
    """Send the same semantic announcement through the shared resolver."""
    context = dict(announcement.data)
    if announcement.event.startswith("error") and announcement.event[5:].isdigit():
        context.setdefault("error_code", int(announcement.event[5:]))
    room_id = (context.get("room_id") if announcement.event in {
        "room_entered", "room_cleaned", "idle_monologue"} else None)
    resolved = resolve_request(announcement.event, context, room_id,
                               excluded_audio=excluded_audio, audio_selector=audio_selector)
    print(time.strftime("%H:%M:%S"), f"event {announcement.event} -> {resolved['kind']}", flush=True)
    try:
        reply, label = await play_resolved(rpc, resolved, current)
        print(time.strftime("%H:%M:%S"), "reply", reply, label, flush=True)
        return label if label and not label.startswith("tts:") else None
    except Exception as exc:
        print(time.strftime("%H:%M:%S"), f"event {announcement.event} failed: {exc}", flush=True)
        return None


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
    app.router.add_get("/api/map/rooms", handle_map_rooms)
    app.router.add_post("/api/resolve", handle_resolve)
    app.router.add_post("/api/preview", handle_preview)
    app.router.add_post("/api/speak", handle_speak)
    app.router.add_post("/api/play", handle_play)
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
