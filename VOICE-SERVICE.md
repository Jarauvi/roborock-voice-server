# Roborock Voice Server: API & Home Assistant

Service: `voice_service.py` (aiohttp) on the host, default `http://<host>:8090`.
Voice sets default to `./voice-sets/<set>/{clips/*.wav, events.json}` and can be relocated with `ROBOROCK_VOICE_SETS_DIR`.
Active set: `voice-sets/active.txt`. Robot: S6 MaxV (a10), using the configured
local-server or Roborock-cloud MQTT transport.
Playback uses the V1 `play_audio` voice-message API (cipher suite 1, fresh
`get_random_pkey`, AES-CBC Ogg Vorbis 16 kHz q8) — no firmware change.

## Run

```sh
cd /path/to/roborock-voice-server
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
| GET | /api/events | – | unified event strategy configuration |
| GET | /api/rooms | – | active voice set's room configuration |
| GET | /api/map/rooms | – | current map room IDs and detected names |
| POST | /api/resolve | `{"event": "...", "context": {...}}` | resolve a strategy without playing audio |
| POST | /api/preview | event, clip, or text payload | render/download WAV without robot I/O |
| POST | /api/speak | `{"clip": "findme.wav"}` | play one clip immediately |
| POST | /api/play | `{"event": "home"}` or `{"clip": "pause.wav"}` | boosted muted playback |
| POST | /api/announce | `{"event": "room_entered", "room_id": 22125}` | resolve and play a semantic announcement |
| PUT | /api/events/{event} | `{...strategy configuration...}` | update one event configuration |
| PUT | /api/rooms/{room_id} | `{...strategy configuration...}` | update one room configuration |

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
clips. Map announcements use the same strategy resolver and playback path below.

## Map announcements and speech output

While cleaning, monitor mode also polls `get_map_v1` every 15 seconds. The
Roborock map parser supplies the robot's current room and recognized obstacle
metadata (type, confidence, and optional photo ID). The monitor seeds its
deduplication state on the first map read, then emits semantic `room_entered`
and `obstacle_detected` announcements on changes, including reported confidence
when available. Room names are taken from the map list when available; otherwise
the room number is used.

Map events carry structured context (room ID/name, obstacle type, confidence,
and optional photo ID) into the same resolver used by REST events. `/api/resolve`
shows which strategy would be selected without connecting to the robot or
playing audio. Room names and per-room output settings live together in the
active voice set's `rooms.json`; `/api/map/rooms` reports the IDs/names exposed
by the robot for mapping those entries.

`POST /api/preview` returns a WAV response for a configured event, a clip, or
provided text. For example, render a sample obstacle announcement and save it
locally without contacting the robot:

```sh
curl -sS -X POST http://localhost:8090/api/preview \
  -H 'Content-Type: application/json' \
  -d '{"event":"obstacle_detected","context":{"description":"shoe","confidence":82}}' \
  -D preview.headers -o preview.wav
```

For AI strategies, the response header `X-Roborock-Voice-Text` contains the generated
text URL-encoded. A preview may call the configured AI or TTS provider, but it
never connects to or plays on the robot. Raw text uses the voice set's default
TTS renderer; configure renderer overrides in `rooms.json` before previewing.

## Home Assistant

HA is on the LAN; point `rest_command` at the host running the service
(e.g. `192.168.1.12:8090`):

```yaml
rest_command:
  roborock_voice_server_play_event:
    url: "http://192.168.1.12:8090/api/play"
    method: POST
    content_type: "application/json"
    payload: '{"event": "{{ event }}"}'
  roborock_voice_server_speak:
    url: "http://192.168.1.12:8090/api/speak"
    method: POST
    content_type: "application/json"
    payload: '{"clip": "{{ clip }}"}'
  roborock_voice_server_set_voice:
    url: "http://192.168.1.12:8090/api/sets/activate"
    method: POST
    content_type: "application/json"
    payload: '{"set": "{{ set }}"}'
  roborock_voice_server_volume:
    url: "http://192.168.1.12:8090/api/volume"
    method: POST
    content_type: "application/json"
    payload: '{"level": {{ level }}}'
```

Example automation (Finnish "charging" when the vacuum docks):

```yaml
automation:
  - alias: Roborock charging announcement
    trigger:
      - platform: state
        entity_id: vacuum.roborock_s6_maxv
        to: "docked"
    action:
      - service: rest_command.roborock_voice_server_play_event
        data: { event: "charging" }
```

Switch voice set by condition, e.g. a different set in the evening:

```yaml
      - service: rest_command.roborock_voice_server_set_voice
        data: { set: "evening" }
```

## Muting the stock (English) voice — test protocol

The robot's installed pack stays English (sid 3); stock announcements are silenced
by holding volume at 0 and raising it only during our clips:

1. Monitor mode (`--monitor`) or `/api/play` saves the current volume, sets 0,
   plays the clip at the configured announcement volume (default 100), waits clip
   duration + 350 ms, sets 0 again, restores the saved volume on exit.
2. Verify: `GET /api/volume` between events must read 0; during a clip it reads the
   configured announcement volume
   only for the clip window (check `voice_service` / monitor log timestamps).
3. Known limitation: if the robot fires a stock announcement *during* our raised
   window, it can be audible. The monitor's `CleaningDelay` waits out positioning
   (≥3 s) and startup (≥8 s) before speaking to avoid overlap.
4. Full suppression of stock voice is not possible without changing the installed
   pack; custom `.pkg` installs are rejected by the firmware (installer error 3).

## Persistence (systemd user unit)

```sh
mkdir -p ~/.config/systemd/user
cp ./roborock-voice-server.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now roborock-voice-server.service
systemctl --user status roborock-voice-server.service
```

Monitor mode as a second unit: same file with `--monitor` in ExecStart,
named `roborock-voice-server-monitor.service`. Run only one monitor at a time.

## Automatic bin events (S6 MaxV)

The a10 reports a missing dustbin as `error_code 9` (no_dustbin). This is not an
immediate bin-latch event: in observed behavior, the robot reports the change only
when cleaning is attempted with the bin missing or after it has been reattached.
The monitor maps `error 9 appears` → `bin_out` and `error 9 clears` → `bin_in`.
Restart the monitor after code changes: it only loads `prompts.py` at startup.

## Announcement strategy configuration

Runnable configuration examples are in [`examples/voice-set`](examples/voice-set).
Copy the JSON files into a voice set to adapt them. They use placeholder clip
names and require a configured TTS renderer before text strategies can resolve.

Both `events.json` and `rooms.json` use the same event-entry fields. Each entry
can configure three independent output strategies:

- `audio`: one or more WAV files; a file is chosen randomly.
- `texts`: one or more prewritten sentences; a sentence is chosen randomly and
  rendered with TTS.
- `ai`: an AI text-generation configuration. It receives the event name and
  structured context, then the generated sentence is rendered with TTS.

`strategy` sets the ordered fallback policy. Its default is
`["audio", "prewritten_tts", "ai_tts"]`: use a configured audio set first,
then configured prewritten text + TTS, then configured AI + TTS. Use a one-item
list to require a specific mode. The `tts` object controls speech rendering;
`ai` controls text generation. They are separate providers and settings.

## TTS engines and provisioning

Bootstrap the repository environment and open the setup menu:

```sh
./setup.sh
```

`setup.sh` creates `.venv` with Python 3.11 if needed, installs all packages
from `requirements.txt` into that environment, and starts `server_setup.py`.
Use `ROBOROCK_VOICE_VENV_DIR` to target the service's existing environment. The menu
configures the active voice set's TTS renderer, AI text generator, and
optional status triggers, plus the robot transport and announcement volume.
Choosing Piper can install the package and download the selected model. The
menu writes configuration only except when you explicitly choose to initialize
cloud login, which requests an email code. It does not connect to the robot or
play audio. API keys entered there are stored in `rooms.json`, whose permissions
are owner-only. When optional triggers are enabled, the menu adds default event
mappings if they are missing; edit `events.json` to customize those lines or
strategies.

## Robot connection and playback volume

The connection and output level are stored separately from voice-set content
in `./data/voice-server.json` (or the configured `ROBOROCK_VOICE_DATA_DIR`):

```json
{
  "transport": "local-server",
  "announcement_volume": 100
}
```

`transport` can be `local-server` or `roborock-cloud`. Local-server mode keeps
using the local server credentials in the private `voice_cmd.py`. Cloud mode
uses the one-time Roborock email-code login initialized from the setup menu;
its cached session is stored owner-only in a separate file. Re-run cloud login
if Roborock expires or rejects that session.

The announcement volume accepts an integer from 0 to 100. Each custom message
temporarily uses this level, then returns the robot to mute between messages;
monitor shutdown restores the volume it found when it started. This setting
does not change the robot's saved in-app volume.

Cloud mode uses Roborock's reverse-engineered cloud API and MQTT protocol, not a
publicly supported developer API. It can reach the robot only while the robot
is connected to that cloud. If it is onboarded to the local server instead,
selecting cloud mode alone will not make it reachable. Cloud transport and
playback have not been tested for this service; first validation should use a
read-only status request.

Piper is the default renderer. Install it and download the default English
voice into the local TTS data directory with:

```sh
bash install_piper.sh
```

The script installs all requirements, including the pinned Piper package, in
the service virtual environment and downloads `en_US-lessac-medium` to
`./data/tts/voices` by default (or `ROBOROCK_VOICE_PIPER_DATA_DIR`). The Python package resolves native
wheels for both Linux ARM64 and x86_64 on supported glibc systems. Set
`ROBOROCK_VOICE_VENV_PYTHON`, `ROBOROCK_VOICE_PIPER_DATA_DIR`, or `ROBOROCK_VOICE_PIPER_VOICE_NAME` to
override the install locations or model. The selected `.onnx` voice model and
its neighboring `.onnx.json` file stay outside the Git repository. The
`tts.voice` setting accepts any downloaded Piper model path, so other languages
can be selected per voice set or per event. Piper itself is GPL-3.0; voice
models have their own license metadata, which should be checked when selecting
a model.

An OpenAI-compatible speech renderer can be selected per voice set, room, or
event:

```json
{
  "engine": "openai-compatible",
  "base_url": "https://tts.example/v1",
  "key_env": "ROBOROCK_VOICE_TTS_API_KEY",
  "model": "provider-tts-model",
  "voice": "provider-voice",
  "response_format": "wav",
  "instructions": "Speak clearly and warmly."
}
```

The adapter sends `POST {base_url}/audio/speech` with the OpenAI-style
`model`, `input`, `voice`, and `response_format` fields; `url` can specify the
full endpoint instead. It requests WAV because the robot playback path accepts
WAV input. OpenAI's current Speech API documentation schedules its existing
Speech API models for shutdown on 6 January 2027, so this adapter does not
choose or assume a model ID; compatible providers supply their own model and
voice names.

```json
{
  "default_tts": {
    "engine": "piper-local",
    "voice": "en_US-lessac-medium.onnx"
  },
  "default_ai": {
    "engine": "openai-compatible",
    "url": "https://example.invalid/v1/chat/completions",
    "key_env": "ROBOROCK_VOICE_AI_KEY",
    "model": "small-model",
    "system": "Write a brief, natural Finnish robot announcement.",
    "prompt_template": "Announce {event}. Context: {context}"
  },
  "rooms": {
    "22125": {
      "name": "Keittiö",
      "strategy": ["audio", "prewritten_tts", "ai_tts"],
      "audio": ["room.wav"],
      "texts": ["Miepä meen keittiöön!", "Keittiöön sitä mennään."],
      "tts": null,
      "ai": null
    }
  }
}
```

Each event uses the same fields, for example:

```json
{
  "obstacle_detected_poop": {
    "strategy": ["audio", "prewritten_tts", "ai_tts"],
    "audio": [],
    "texts": ["Jätös havaittu, kierrän sen!"],
    "ai": null,
    "tts": null
  }
}
```

Per-entry `tts`/`ai` settings override the voice-set defaults. The default
resolver accepts the existing `{audio, texts, tts}` entries and legacy
audio-only lists, so existing voice-set data remains usable during migration.
If text modes are configured but no renderer exists, resolution reports them as
unavailable instead of attempting playback.

## Optional status announcements

Telemetry-derived announcements are opt-in. Add the event's output mapping to
`events.json`, then configure thresholds or switches in the voice set's
`monitor.json`. Missing options mean disabled; the example voice set includes
the complete disabled-by-default file. These settings are read while the
monitor runs, so changing them does not require restarting it. `rooms.json` is
reserved for room names and room-specific announcements.

```json
{
  "battery_below": [],
  "docked": false,
  "charging_complete": false,
  "obstacle_min_confidence": 0,
  "cleaning_progress": {"area_m2": [], "minutes": []},
  "fan_power_changed": false
}
```

- `battery_below`: percentage thresholds, e.g. `[20, 10]`; fires when battery
  crosses downward through a threshold and re-arms after rising five points
  above it.
- `docked`: use the `docked` event instead of the usual `charging` event when
  the robot enters charging, avoiding two announcements for one transition.
- `charging_complete`: announce the transition into the robot's
  `charging_complete` state.
- `cleaning_progress`: area in square metres and elapsed minutes, e.g.
  `{"area_m2": [20], "minutes": [30]}`. Each threshold fires once per job.
- `fan_power_changed`: announce a reported `fan_power` change during cleaning.
  The value can also change automatically, so enable this only if those updates
  are useful in your setup.
- `obstacle_min_confidence`: announce detected objects only when their reported
  confidence meets this 0–100 threshold. `0` keeps all detections, including
  detections without a confidence value.

The emitted event keys are `battery_low`, `docked`, `charging_complete`,
`cleaning_milestone`, and `cleaning_power_changed`. They still need a configured
audio or text strategy in `events.json`; otherwise the resolver safely skips
playback. Optional events wait behind ordinary status announcements and are
discarded during quiet hours. Their queue is capped at eight; repeated identical
events are coalesced, and pending fan-power updates collapse to the newest one.
Status/error announcements take priority over this optional queue. Playback
requests from the API and monitor share a file lock, so their custom messages do
not interrupt each other across the two service processes.

Map-generated context includes `room_id`, `room_name`, `type`, `description`,
`confidence`, `photo_id`, and map coordinates where applicable. AI prompt
templates can use `{event}`, `{context}`, and individual context keys such as
`{room_name}` or `{confidence}`. Keep API keys in protected local config rather
than committing secrets.

Safe inspection APIs:

- `GET /api/rooms` and `GET /api/events` read the active configuration.
- `GET /api/map/rooms` reads the robot's current map room IDs/names.
- `POST /api/resolve {"event":"obstacle_detected", "context":{"type":3,"confidence":87}}`
  selects a strategy and variant without audio playback or a robot connection.
- `PUT /api/rooms/{room_id}` and `PUT /api/events/{event}` update settings.
- `POST /api/announce` resolves and plays the selected output.

Object type-specific keys (for example `obstacle_detected_poop`) are tried
before the generic `obstacle_detected` key. Room-specific settings are tried
before generic `room_entered` event settings.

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
