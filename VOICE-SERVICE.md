# Roborock Voice Server: API & Home Assistant

Service: `voice_service.py` (aiohttp) on the host, default `http://<host>:8090`.
Voice sets default to `./voice-sets/<set>/{clips/*.wav, events.json}` and can be relocated with `ROBOROCK_VOICE_SETS_DIR`.
Active set: `voice-sets/active.txt`. Robot: S6 MaxV (a10), using the configured
local-server or Roborock-cloud MQTT transport.
Playback uses the V1 `play_audio` voice-message API (cipher suite 1, fresh
`get_random_pkey`, AES-CBC Ogg Vorbis 16 kHz q8) — no firmware change.
Roborock messages are limited to about 10 seconds (10.1 seconds after encoding);
source WAV or TTS output over 10 seconds is sped up to about 9.8 seconds to fit.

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
| GET | /api/events | – | unified event output configuration |
| GET | /api/rooms | – | active voice set's room configuration |
| GET | /api/map/rooms | – | current map room IDs and detected names |
| POST | /api/resolve | `{"event": "...", "context": {...}}` | resolve output and fallbacks without playing audio |
| POST | /api/preview | event, clip, or text payload | render/download WAV without robot I/O |
| POST | /api/speak | `{"clip": "findme.wav"}` | play one clip immediately |
| POST | /api/play | `{"event": "home"}` or `{"clip": "pause.wav"}` | boosted muted playback |
| POST | /api/announce | `{"event": "room_entered", "room_id": 22125}` | resolve and play a semantic announcement |
| PUT | /api/events/{event} | `{...event output...}` | update one event configuration |
| PUT | /api/rooms/{room_id} | `{...room output...}` | update one room configuration |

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
clips. Map announcements use the same output resolver and playback path below.

## Map announcements and speech output

While cleaning, monitor mode also polls `get_map_v1` every 15 seconds. The
Roborock map parser supplies the robot's current room and recognized obstacle
metadata (type, confidence, and optional photo ID). The monitor seeds its
deduplication state on the first map read, then detects `room_entered` and
`obstacle_detected` events on changes. Obstacle announcements are disabled
unless `events.obstacle_detected.enabled` is `true`. Room names are taken from
the map list when available; otherwise the room number is used.

Map events carry structured context (room ID/name, obstacle type, confidence,
and optional photo ID) into the same resolver used by REST events. `/api/resolve`
shows the selected output and fallbacks without connecting to the robot or
playing audio. Room names and per-room output settings live together in the
active voice set's `rooms.json`; `/api/map/rooms` reports the IDs/names exposed
by the robot for mapping those entries.

`POST /api/preview` returns a WAV response for a configured event, a clip, or
provided text. Enable `obstacle_detected` in `events.json` before previewing it.
Then render a sample obstacle announcement and save it locally without
contacting the robot:

```sh
curl -sS -X POST http://localhost:8090/api/preview \
  -H 'Content-Type: application/json' \
  -d '{"event":"obstacle_detected","context":{"description":"shoe","confidence":82}}' \
  -D preview.headers -o preview.wav
```

For AI output, the response header `X-Roborock-Voice-Text` contains the generated
text URL-encoded. A preview may call the configured AI or TTS provider, but it
never connects to or plays on the robot. Raw text uses the voice set's shared
speech renderer from `settings.json`; event and room entries select text
variants and provide event-specific AI prompts.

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
   (≥3 s) and startup (≥8 s) before speaking to avoid overlap. For events delayed
   by this window, AI generation, speech synthesis, and encoding begin as soon as
   the event is detected and run during the wait; playback starts when the delay
   expires.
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
JSON settings are read during event resolution; restart the monitor after changing
Python code.

## Voice-set JSON files

For the complete JSON schema and field reference, see [`examples/voice-set/JSON-REFERENCE.md`](examples/voice-set/JSON-REFERENCE.md). It documents `settings.json`, `events.json`, `rooms.json`, output fallback, optional triggers, and prompt configuration.

Each JSON file has one responsibility:

- `settings.json` contains voice-set-wide providers and shared AI prompts.
- `events.json` contains native event outputs and prompts, object-type variants,
  and optional trigger settings.
- `rooms.json` contains room names and room-specific event outputs and prompts.

Each event output has `audio` WAV choices, `tts` prewritten speech choices, and
`ai` prompt choices. The fixed fallback order is AI, then TTS, then audio.
Provider configuration is shared through `settings.json`; prompts are edited
directly in the event or room JSON.

## TTS engines and provisioning

Bootstrap the repository environment and open the setup menu:

```sh
./setup.sh
```

`setup.sh` creates `.venv` with Python 3.13 if needed, upgrades an existing
virtual environment to 3.13, reinstalls all packages from `requirements.txt`,
and starts `server_setup.py`.
Use `ROBOROCK_VOICE_VENV_DIR` to target the service's existing environment. The menu
configures the active voice set's TTS renderer, AI text generator, and
optional status triggers, plus the robot transport and announcement volume.
Choosing Piper can install the package and download the selected model. The
menu can initialize local-server login with the server's configured protocol
email and six-digit PIN, or official-cloud login with an emailed code. It caches
the resulting session privately. It can also prompt for the robot local key and
DUID and store them in the private data directory. POSIX installs use
owner-only file permissions; Windows uses the folder ACL. It does not connect
to the robot or play audio. API keys entered there are stored in `settings.json`, whose
permissions are owner-only. Optional triggers and their output mappings are
saved together in `events.json`.

## Robot connection and playback volume

The connection and output level are stored separately from voice-set content
in `./data/voice-server.json` (or the configured `ROBOROCK_VOICE_DATA_DIR`):

```json
{
  "transport": "local-server",
  "announcement_volume": 100
}
```

`transport` can be `local-server` or `roborock-cloud`. Local-server mode uses
the email-code login initialized from the setup menu and the robot local key
and DUID entered there. These are stored in private files in `data/`
(owner-only permissions on POSIX, folder ACL on Windows). Cloud
mode uses the email-code login initialized from the setup menu; its cached
session is stored owner-only in a separate file. Re-run the corresponding
login if Roborock expires or rejects that session. Choose “Configure robot
device credentials” in the setup menu to create or update the credential file;
no Python module needs to be written by hand.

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

An OpenAI-compatible or Mistral speech renderer can be selected per voice set,
room, or event. For Mistral Voxtral TTS, use its native adapter:

```json
{
  "engine": "mistral",
  "base_url": "https://api.mistral.ai/v1",
  "key_env": "MISTRAL_API_KEY",
  "model": "voxtral-mini-tts-3-0",
  "voice_id": "voice_478",
  "response_format": "wav"
}
```

The adapter uses Mistral's `voice_id` field and decodes the JSON `audio_data`
base64 result to WAV. Mistral's current speech endpoint does not support the
`instructions` field. Provider-specific options include `expressiveness`
(1–4), `phoneme_hints`, and `watermarking`. See [Mistral speech generation](https://docs.mistral.ai/studio/audio/text-to-speech/generate-speech).

**ElevenLabs:**

```json
{
  "engine": "elevenlabs",
  "base_url": "https://api.elevenlabs.io/v1",
  "key_env": "ELEVENLABS_API_KEY",
  "voice_id": "your_voice_id",
  "model": "eleven_multilingual_v2",
  "output_format": "wav_24000",
  "voice_settings": {
    "stability": 0.5,
    "similarity_boost": 0.75,
    "style": 0.0,
    "use_speaker_boost": true,
    "speed": 1.0
  }
}
```

The adapter uses the `xi-api-key` header and requests WAV output. ElevenLabs
settings are provider-specific; `speed` is supported only by models that accept
it (for example, `eleven_multilingual_v2` and `eleven_flash_v2_5`).

**Azure Speech:**

```json
{
  "engine": "azure-speech",
  "region": "eastus2",
  "key_env": "AZURE_SPEECH_KEY",
  "voice": "en-US-AriaNeural",
  "locale": "en-US",
  "style": "cheerful",
  "style_degree": 1.0,
  "rate": "+5%",
  "pitch": "+0%",
  "output_format": "riff-24khz-16bit-mono-pcm"
}
```

Azure delivery controls are rendered as SSML. `style`, `style_degree`, `role`,
`rate`, `pitch`, and `volume` are optional and depend on voice support. The
adapter requests RIFF/WAV PCM for robot playback.

For other providers that implement the OpenAI-compatible binary-WAV contract,
use:

```json
{
  "engine": "openai-compatible",
  "base_url": "https://tts.example/v1",
  "key_env": "ROBOROCK_VOICE_TTS_API_KEY",
  "model": "provider-tts-model",
  "voice": "provider-voice",
  "response_format": "wav",
  "instructions": "Speak clearly and warmly.",
  "speed": 1.0
}
```

The adapter sends `POST {base_url}/audio/speech` with the OpenAI-style
`model`, `input`, `voice`, and `response_format` fields; `url` can specify the
full endpoint instead. It requests WAV because the robot playback path accepts
WAV input. OpenAI's current Speech API documentation schedules its existing
Speech API models for shutdown on 6 January 2027, so this adapter does not
choose or assume a model ID; compatible providers supply their own model and
voice names. The OpenAI Speech endpoint accepts `instructions` and `speed`, but
provider-compatible services may reject or interpret those fields differently.

```json
{
  "speech": {"engine": "piper-local", "voice": "en_US-lessac-medium.onnx"},
  "text_generation": {"engine": "none"}
}
```

## AI text generation

The AI adapter sends one standard chat-completions request to any provider
implementing the OpenAI-compatible request and response shape. Set the endpoint
URL, model, and either an API key or an environment-variable name. For example,
Mistral documents an OpenAI-compatible endpoint at
`https://api.mistral.ai/openai/v1/chat/completions`:

```json
{
  "text_generation": {
    "engine": "openai-compatible",
    "url": "https://api.mistral.ai/openai/v1/chat/completions",
    "model": "YOUR_MODEL_ID",
    "key_env": "MISTRAL_API_KEY",
    "max_tokens": 100,
    "reasoning_effort": "none",
    "system": "Write one brief, natural English robot announcement. Use only the provided facts.",
    "prompt_template": "Announce {event}. Context: {context}"
  }
}
```

The setup menu asks for the endpoint, model, credential, and response-token
limit, plus an optional `reasoning_effort` value. Set this to
`none` for providers and models that support disabling reasoning; the service
forwards it as a provider parameter and excludes thinking chunks from the
spoken text. For example, Mistral Small 4 supports `reasoning_effort: "none"`.
Check provider and model support before setting it. The service calls the model API directly; it does not
launch a provider's coding-agent CLI. Provider-specific or non-compatible APIs
need a dedicated adapter. Mistral's Vibe CLI sign-in is separate; this service
needs an API key accepted by the configured endpoint. See [Mistral's
chat-completions endpoint documentation](https://docs.mistral.ai/inference/conversations/chat-completion/)
and [Vibe's API-key guidance](https://docs.mistral.ai/vibe/code/cli/api-keys-profiles/).

Shared AI prompts are visible in `settings.json` under
`text_generation.system` and `text_generation.prompt_template`. Event prompts
are the `ai` string arrays in `events.json`; room-specific prompt arrays live
beside their output choices in `rooms.json`. The service no longer keeps
per-event prompt defaults in Python or exposes prompt editing in the setup menu.
Edit these JSON files directly. Each AI prompt may use `{event}`, `{context}`,
and context fields for that event, such as `{room_name}` or `{confidence}`.
The provider URL, model, and credentials remain shared in `settings.json`.

Run `./setup.sh` again on Linux or `setup.bat` on Windows and choose
**Configure AI provider** to configure the shared provider. Edit prompt strings
in the JSON files. For Docker, rerun the setup service after rebuilding.

Obstacle variants are nested under one semantic event:

```json
{
  "events": {
    "obstacle_detected": {
      "enabled": true,
      "minimum_confidence": 0,
      "default": {
        "audio": [],
        "tts": ["I noticed an object and will avoid it."],
        "ai": ["Name only the detected object, with a dry little quip. Do not claim you avoided it. Context: {context}"]
      },
      "by_type": {
        "type_3": {"audio": [], "tts": [], "ai": ["Describe only the obstacle in context, with a playful quip. Context: {context}"]},
        "cable": {"audio": [], "tts": ["A cable is in my way."], "ai": []}
      }
    }
  }
}
```

The resolver tries `by_type.type_<number>`, then the official object-name slug,
then `default`. Missing a typed entry falls through to the generic output.
Native event entries use their event names as keys, including `error1` through
`error24`, `bin_in`, `bin_out`, `charging`, `pause`, and the other WAV names in
`audio.csv`. `sync_csv.py` maps each available WAV to its event entry.

## Optional status announcements

Telemetry-derived announcements are opt-in. Their `enabled` flag and trigger
thresholds sit on the same event entry as the output in `events.json`. Missing
entries and `enabled: false` mean disabled. The monitor rereads event
configuration while running, so edits take effect without restarting it.
Object detections are map-derived rather than telemetry triggers, but their
announcements are also opt-in through `obstacle_detected.enabled`.

```json
{
  "events": {
    "battery_low": {"enabled": false, "thresholds": [], "audio": [], "tts": [], "ai": []},
    "docked": {"enabled": false, "audio": [], "tts": [], "ai": []},
    "charging_complete": {"enabled": false, "audio": [], "tts": [], "ai": []},
    "cleaning_milestone": {"enabled": false, "thresholds": {"area_m2": [], "minutes": []}, "audio": [], "tts": [], "ai": []},
    "cleaning_power_changed": {"enabled": false, "audio": [], "tts": [], "ai": []},
    "idle_monologue": {"enabled": false, "minimum_interval_minutes": 8, "maximum_interval_minutes": 15, "max_per_job": 2, "remember_events": false, "memory_days": 7, "proximity_radius": 1000, "audio": [], "tts": [], "ai": []},
    "obstacle_detected": {"enabled": false, "minimum_confidence": 0, "default": {"audio": [], "tts": [], "ai": []}, "by_type": {}}
  }
}
```

- `battery_below`: percentage thresholds, e.g. `[20, 10]`; fires when battery
  crosses downward through a threshold and re-arms after rising five points
  above it.
- `docked`: use this event instead of `charging` when the robot enters the
  charging state, avoiding two announcements for one transition.
- `charging_complete`: announce the transition into the robot's
  `charging_complete` state.
- `cleaning_progress`: area in square metres and elapsed minutes, e.g.
  `{"area_m2": [20], "minutes": [30]}`. Each threshold fires once per job.
- `fan_power_changed`: announce a reported `fan_power` change during cleaning.
  The value can also change automatically, so enable this only if those updates
  are useful in your setup.
- `obstacle_detected.minimum_confidence`: announce objects only when their reported
  confidence meets this 0–100 threshold. `0` keeps all detections, including
  detections without a confidence value.
- `obstacle_detected.enabled`: map object announcements are off by default;
  set this to `true` to opt in.
- `idle_monologue`: timed speech during active cleaning, disabled by default.
  Configure its normal `audio`, `tts`, and `ai` outputs together with
  `minimum_interval_minutes`, `maximum_interval_minutes`, and `max_per_job`.
  Each interval is randomized within the configured range, with a cap per
  cleaning job. Monologues wait behind status and queued optional events and
  respect quiet hours. Set `remember_events: true` to keep recent monitor events
  locally in `ROBOROCK_VOICE_DATA_DIR/event-memory.json`, including errors,
  room transitions, and map-reported objects. Entries include timestamps and
  map coordinates/room when available; `memory_days` controls retention
  (1–30 days). No camera images or photo IDs are stored. `proximity_radius`
  selects memories near the robot's current coordinates on the same map, so
  returning to a remembered spot can prompt a callback. Set it to `0` to
  disable location matching. AI receives the summary as `recent_memories`.

The emitted event keys are `battery_low`, `docked`, `charging_complete`,
`cleaning_milestone`, and `cleaning_power_changed`. They still need a configured
audio, TTS, or AI output in `events.json`; otherwise the resolver safely skips
playback. Optional events wait behind ordinary status announcements and are
discarded during quiet hours. Their queue is capped at eight; repeated identical
events are coalesced, and pending fan-power updates collapse to the newest one.
Status/error announcements take priority over this optional queue. Playback
requests from the API and monitor share a file lock, so their custom messages do
not interrupt each other across the two service processes.

Map-generated context includes `room_id`, `room_name`, `type`, `description`,
`confidence`, `photo_id`, and map coordinates where applicable. During
segment (selected-room) cleaning, a change in the robot's detected room emits
`room_cleaned` for the previous room and `room_entered` for the new one. This
is inferred from location changes; the map parser does not provide a definitive
room-completion flag, and the final room may have no following transition.
AI prompt templates can use `{event}`, `{context}`, and individual context keys such as
`{room_name}` or `{confidence}`. Keep API keys in protected local config rather
than committing secrets.

Safe inspection APIs:

- `GET /api/rooms` and `GET /api/events` read the active configuration.
- `GET /api/map/rooms` reads the robot's current map room IDs/names.
- `POST /api/resolve {"event":"obstacle_detected", "context":{"type":3,"confidence":87}}`
  selects an output and fallback variants without audio playback or a robot connection.
- `PUT /api/rooms/{room_id}` and `PUT /api/events/{event}` update settings.
- `POST /api/announce` resolves and plays the selected output.

Obstacle variants are selected from `events.obstacle_detected.by_type` before
the generic `default` output. Room-specific settings are tried before the
generic `room_entered` or `room_cleaned` event settings.

## Sync the event catalog

`audio.csv` is an optional two-column English phrase catalog: output filename,
then text for the recording. It is intended for manual batch synthesis with a
cloud TTS tool. Generate WAVs using the listed filenames and place them in the
active voice set's `clips/` directory. Only `.wav` rows are batch-generation
inputs; remaining rows are semantic room and obstacle text variants.
Generated audio is not included in the repository. Room phrases use generic room-change keys so the catalog does not
depend on anyone's room IDs. The CSV's obstacle and room text keys are also
useful as prewritten TTS alternatives. Room-specific idle lines use
`room_<room_id>_idle_monologue`; replace the example ID with the matching room
ID from `rooms.json` before syncing.

`sync_csv.py` maps each `<event>.wav` row to an `events.json` audio source when
that WAV exists in the active set's `clips/` folder. Obstacle text keys map to
`events.obstacle_detected.default` or
`events.obstacle_detected.by_type.<official_slug>`; room text keys map to
`rooms.<room_id>.events.room_entered`; `room_<room_id>_idle_monologue` rows map
to `rooms.<room_id>.events.idle_monologue`. Run it after editing `audio.csv`:
`.venv/bin/python sync_csv.py [set]`.

Object resolution checks `by_type.type_<number>`, then the parser's official
object-name slug, then the generic `default` entry. Unknown or unmapped types
use the generic obstacle output.
