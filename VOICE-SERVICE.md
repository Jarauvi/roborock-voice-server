# Ropso voice service — API & Home Assistant

Service: `voice_service.py` (aiohttp) on the host, default `http://<host>:8090`.
Voice sets: `/opt/kotikallio/data/roborock/voice-sets/<set>/{clips/*.wav, events.json}`.
Active set: `voice-sets/active.txt`. Robot: S6 MaxV (a10) via local server MQTT 8883.
Playback uses the V1 `play_audio` voice-message API (cipher suite 1, fresh
`get_random_pkey`, AES-CBC Ogg Vorbis 16 kHz q8) — no firmware change, no cloud.

## Run

```sh
cd /home/jarno/ropso-voice-pack
.venv/bin/python -u voice_service.py --host 0.0.0.0 --port 8090   # API
.venv/bin/python -u voice_service.py --monitor                   # event monitor (muted between clips)
```

## REST API

| Method | Path | Body | Purpose |
|---|---|---|---|
| GET | /api/status | – | robot status, volume, active sound pack, active set |
| GET | /api/volume | – | current volume |
| POST | /api/volume | `{"level": 0-100}` | set volume |
| GET | /api/sets | – | `{"sets": [...], "active": "..."}` |
| GET | /api/sets/active | – | active set name |
| POST | /api/sets/activate | `{"set": "default"}` | switch whole voice set |
| GET | /api/events | – | event → clip list of active set |
| GET | /api/rooms | – | current map room IDs and resolved names |
| POST | /api/speak | `{"clip": "findme.wav"}` | play one clip immediately |
| POST | /api/play | `{"event": "home"}` or `{"clip": "pause.wav"}` | boosted muted playback (random clip per event) |

The API accepts every event key in the active set's `events.json`. Monitor mode
automatically emits only events that can be inferred from S6 MaxV status:

- Cleaning mode changes: `start`/`resume_clean`, `spot`/`resume_spot`,
  `zone`/`resume_zone`, and `room`/`resume_room`.
- Pause and navigation: `pause`, `home`, `goto`, `goto_complete`,
  `positioning`, `remote`, and `remote_complete`.
- Completion: `clean_finish`, `zone_complete`, or `room_complete`, when the
  `in_cleaning` status changes from an active mode to `complete` while leaving
  that cleaning mode. A pause alone does not count as completion.
- Errors: `error1`–`error19`, `error21`–`error24`, `error_internal` for code 32,
  and `bin_out`/`bin_in` for dustbin error 9 appearing/clearing.
- Charging: `charging` on transition to the charging state.

Other catalog entries remain callable through `/api/play`; the status monitor
does not guess at events such as firmware-update phases, button-specific
commands, partial room/zone results, or find-me requests when status does not
identify those causes. Each monitor event must also exist in the active set's
`events.json`; one clip is picked at random when a clip event has multiple
clips. Map announcements use the separate text/metadata path below.

## Map announcements and speech output

While cleaning, monitor mode also polls `get_map_v1` every 15 seconds. The
Roborock map parser supplies the robot's current room and recognized obstacle
metadata (type, confidence, and optional photo ID). The monitor seeds its
deduplication state on the first map read, then emits semantic `room_entered`
and `obstacle_detected` announcements on changes, including reported confidence
when available. Room names are taken from the map list when available; otherwise
the room number is used.

These announcements carry an event name, structured data, and prepared text,
separate from static voice-set clip events. A room entry plays its configured
clip when one exists; otherwise room and obstacle text is written to the
service log because no text-to-speech provider is configured. A future TTS or
AI-to-TTS renderer can consume the same announcement contract without changing
map detection or event tracking.

Room name overrides live in `room_names.json` in the project directory. First
call `GET /api/rooms` to see the current map ID and room IDs, then edit the file:

```json
{
  "<map_id>": {
    "<room_id>": "Kitchen"
  }
}
```

Use the numeric IDs as JSON string keys. Overrides take priority over Roborock's
room names and are re-read during map polling, so editing the file does not
require a service restart. A `default` object can be used instead of a map ID
when the same room IDs and names should apply to every map.

Optional room-entry clips are configured separately in `room_audio.json`, using
the same map and room IDs:

```json
{
  "<map_id>": {
    "<room_id>": "kitchen.wav"
  }
}
```

The WAV must exist in the active voice set's `clips/` directory. `GET /api/rooms`
shows the clip assigned to each room. Both JSON files are re-read during map
polling, so edits take effect without restarting the service.

## Home Assistant

HA is on the LAN; point `rest_command` at the host running the service
(e.g. `192.168.1.12:8090`):

```yaml
rest_command:
  ropso_play_event:
    url: "http://192.168.1.12:8090/api/play"
    method: POST
    content_type: "application/json"
    payload: '{"event": "{{ event }}"}'
  ropso_speak:
    url: "http://192.168.1.12:8090/api/speak"
    method: POST
    content_type: "application/json"
    payload: '{"clip": "{{ clip }}"}'
  ropso_set_voice:
    url: "http://192.168.1.12:8090/api/sets/activate"
    method: POST
    content_type: "application/json"
    payload: '{"set": "{{ set }}"}'
  ropso_volume:
    url: "http://192.168.1.12:8090/api/volume"
    method: POST
    content_type: "application/json"
    payload: '{"level": {{ level }}}'
```

Example automation (Finnish "charging" when the vacuum docks):

```yaml
automation:
  - alias: Ropso announces charging
    trigger:
      - platform: state
        entity_id: vacuum.roborock_s6_maxv
        to: "docked"
    action:
      - service: rest_command.ropso_play_event
        data: { event: "charging" }
```

Switch voice set by condition, e.g. a different set in the evening:

```yaml
      - service: rest_command.ropso_set_voice
        data: { set: "evening" }
```

## Muting the stock (English) voice — test protocol

The robot's installed pack stays English (sid 3); stock announcements are silenced
by holding volume at 0 and raising it only during our clips:

1. Monitor mode (`--monitor`) or `/api/play` saves the current volume, sets 0,
   plays the clip at 100, waits clip duration + 350 ms, sets 0 again, restores the
   saved volume on exit.
2. Verify: `GET /api/volume` between events must read 0; during a clip it reads 100
   only for the clip window (check `voice_service` / monitor log timestamps).
3. Known limitation: if the robot fires a stock announcement *during* our raised
   window, it can be audible. The monitor's `CleaningDelay` waits out positioning
   (≥3 s) and startup (≥8 s) before speaking to avoid overlap.
4. Full suppression of stock voice is not possible without changing the installed
   pack; custom `.pkg` installs are rejected by the firmware (installer error 3).

## Persistence (systemd user unit)

```sh
mkdir -p ~/.config/systemd/user
cp ~/ropso-voice-pack/roborock-voice.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now roborock-voice.service
systemctl --user status roborock-voice.service
```

Monitor mode as a second unit: same file with `--monitor` in ExecStart,
named `ropso-voice-monitor.service`. Run only one monitor at a time.

## Automatic bin events (S6 MaxV)

The a10 reports a missing dustbin as `error_code 9` (no_dustbin). This is not an
immediate bin-latch event: in observed behavior, Ropso reports the change only
when cleaning is attempted with the bin missing or after it has been reattached.
The monitor maps `error 9 appears` → `bin_out` and `error 9 clears` → `bin_in`.
Restart the monitor after code changes: it only loads `prompts.py` at startup.

## Room-aware announcements (unified rooms.json)

One file per voice set — `/opt/kotikallio/data/roborock/voice-sets/<set>/rooms.json` —
maps each room to **both** pre-recorded audio and TTS texts:

```json
{"default_tts": {"engine": "none"},
 "rooms": {"22125": {"name": "Keittiö",
                     "audio": ["room.wav"],
                     "texts": ["Miepä meen keittiöön."],
                     "tts": {"engine": "piper-local", "voice": "fi_FI-..."}}}}
```

Resolution order per announcement: `audio` (random clip) → `texts` (random text)
→ rendered via `tts` engine (room override, else `default_tts`). Engines
(`tts.py`): `piper-local`, `online` (HTTP TTS API), `ai` (LLM generates the text,
then renders via `render_engine`). Set `audio: []` to force TTS for a room.

API:
- `GET /api/rooms` — active set's rooms.json
- `PUT /api/rooms/{room_id}` — update `{name, audio, texts, tts}` (merge)
- `POST /api/announce {"event": "room_entered", "room_id": 22125}` — resolve + play
  (optional `"text"` forces a one-off text; `"tts"` overrides the engine)

The 13 room names are seeded from the robot's map (22124 Makuuhuone … 22136 Kylpyhuone).

## Unified event mappings (audio + TTS + AI for every event)

`events.json` now uses the same schema as `rooms.json` — every event maps to
`{"audio": [...], "texts": [...], "tts": {...}}`. Resolution order: audio clip
(random) → prewritten text (random) → TTS engine; `{"engine": "ai"}` in `tts`
has an LLM generate the text from the event context, then renders it.
Legacy plain-list entries are accepted and treated as audio-only.

- `GET /api/events` — active set's unified event map (audio files include their
  Finnish transcription from clips.json)
- `PUT /api/events/{event}` — merge-update `{audio, texts, tts}` for an event
- `POST /api/play {"event": "home"}` — now resolves through the unified schema
  (audio first; set `"audio": []` on the event to force TTS/AI)

Seeded example texts for home, charging, start, pause, goto_complete, bin_in/out.

## Object/obstacle detections

The map monitor (`map_events.py`) emits semantic `obstacle_detected`
announcements with a ready Finnish sentence ("Havaitsin esteen: <kategoria>.
Varmuus <n> prosenttia."). `events.json` has an `obstacle_detected` entry with
no audio/texts, so the monitor uses the detection's own sentence and renders it
through the set's `default_tts` (or the entry's `tts`) — configure
`default_tts: {"engine": "piper-local"|"online"|"ai", ...}` to voice detections.
`room_entered` is mapped the same way (audio clip per room via rooms.json).

## audio_fi.csv also covers obstacles and rooms

`sync_csv.py` folds the csv into the set files: `<name>.wav` rows → clips.json
transcriptions; `obstacle_detected[_N]` → events.json `obstacle_detected.texts`;
`room_entered[_N]` → its texts; `room_<id>[_N]` → rooms.json `rooms["<id>"].texts`.
Run after editing the csv: `.venv/bin/python sync_csv.py [set]`

## Type-matched obstacle announcements

`obstacle_detected` resolves by the detection's category: the monitor slugifies
`description`/`type` and tries `obstacle_detected_<slug>` first, falling back to
generic `obstacle_detected`. Add typed lines to audio_fi.csv as
`obstacle_detected_<slug>[_N]` (examples seeded: kaapeli, kenkä, lelu, vesikulho),
then run `sync_csv.py`. Unknown types use the generic texts.

## Official obstacle type matching

Obstacle keys use the parser's official `KNOWN_OBSTACLE_TYPES` names
(vacuum_map_parser_roborock): `obstacle_detected_<official_name_slug>`
(cable, pet_waste, shoes, poop, pedestal, extension_cord, weighting_scale,
clothes, dustpan, furniture_with_a_crossbar, pet, fabric_paper_balls), plus
`obstacle_detected_type_<int>` for the raw numeric type. Resolution order:
`type_<int>` → official-name slug → generic `obstacle_detected`. Add lines in
audio_fi.csv as `obstacle_detected_<official_slug>[_N]` and run sync_csv.py.
