# roborock-voice-server

Custom voice announcements for Roborock vacuum robots. This service maps robot
status, room, and detected-object events to recorded or synthesized speech
without replacing the installed voice pack or modifying firmware.

It can play recorded WAV variants, speak prewritten text with TTS, or generate a
short announcement from event context with AI and TTS. The service runs on a
Linux host and connects to the robot over MQTT.

> [!NOTE]
> The default connection is the local Roborock server. Official-cloud
> connection is available as an experimental option and has not been validated
> end to end in this service.

## What it can do

- **Announce robot events:** cleaning, pause/resume, navigation, completion,
  charging, supported errors, and dustbin error transitions.
- **Talk about the map:** announce room changes and detected objects using
  available room names, object types, descriptions, and confidence values.
- **Use three output styles:** prerecorded audio, prewritten text rendered by
  TTS, or AI-generated text rendered by TTS. Each strategy can have multiple
  random variants and an ordered fallback policy.
- **Configure rooms:** assign names and room-specific announcements by map room
  ID; room rules can override general event rules.
- **Choose TTS engines:** run Piper locally by default, or use an
  OpenAI-compatible speech endpoint. AI wording generation is configured
  separately from speech rendering.
- **Add optional status triggers:** battery thresholds, docking, charge
  completion, cleaning milestones, fan-power changes, and an obstacle
  confidence threshold. Optional status triggers are off by default.
- **Integrate with Home Assistant or other clients:** use the REST API to
  inspect, resolve, preview, configure, or request announcements.
- **Set announcement volume:** choose 0–100. The monitor mutes the robot between
  custom messages and restores the volume it found when it shuts down.

## How it works

```mermaid
flowchart LR
    R[Robot status and map] --> M[Event monitor]
    HA[Home Assistant or REST client] --> API[REST API]
    M --> E[Event and room resolver]
    API --> E
    E -->|audio| W[Recorded WAV]
    E -->|prewritten text| T[TTS renderer]
    E -->|AI context| AI[AI text generator]
    AI --> T
    W --> C[WAV to Ogg/Vorbis conversion]
    T --> C
    C --> P[Encrypted play_audio over MQTT]
    P --> R
```

Map events include the fields the robot reports, such as room ID/name, object
type, description, confidence, and a photo ID where available. AI receives
structured text context. The service does not currently fetch obstacle photos
or provide live camera frames to AI.

The playback path converts audio to mono Ogg/Vorbis, encrypts the V1
`play_audio` payload, and sends it through MQTT. Encoded audio is kept within
the robot protocol's message-size limit; longer clips may be sped up and
quality/sample rate may be reduced to fit.

## Install

### Requirements

- Linux on ARM64 or x86_64; Python 3.11 is used by default.
- Network access from the host to the selected Roborock MQTT service.
- A configured voice set and the private local-server credentials file for
  local-server mode.

### 1. Prepare a voice set

The setup menu needs an active voice set. Runtime voice sets live at
`/opt/kotikallio/data/roborock/voice-sets/<set-name>/`.
Create a starter set from the example templates:

```sh
set_dir=/opt/kotikallio/data/roborock/voice-sets/default
mkdir -p "$set_dir/clips"
cp examples/voice-set/events.json examples/voice-set/rooms.json \
  examples/voice-set/monitor.json "$set_dir/"
printf 'default\n' > /opt/kotikallio/data/roborock/voice-sets/active.txt
```

Make sure the service account can read and write the runtime data directory.
Copy your WAV clips into `clips/` and edit the example room ID, room names,
strategies, and provider settings. The examples contain placeholder audio names
and an AI endpoint; the resolver skips unavailable clips and does not contact a
provider until text generation or TTS is requested.

### 2. Add private connection credentials

For local-server mode, place the private `voice_cmd.py` file in the repository
root. The file is gitignored and must never be committed. It provides the
local-server account details plus the device key and ID required by the V1
protocol. Those values are not included in this repository.

### 3. Create and provision the virtualenv

Run the bootstrap from the repository:

```sh
./setup.sh
```

It creates `.venv` with Python 3.11 if needed, installs every package from
`requirements.txt` into the selected environment, and opens the setup menu.
The requirements include `python-roborock`, MQTT and audio dependencies, and
the pinned local Piper package.

To use an existing service virtualenv, set `ROPSO_VENV_DIR` before running
`setup.sh`. To create a venv with another Python executable, set
`ROPSO_BOOTSTRAP_PYTHON`. Re-running the bootstrap installs any missing
requirements into the selected venv.

### 4. Configure voice, transport, and volume

The menu can configure the active voice set's TTS renderer, AI text generator,
optional status triggers, robot transport, and announcement volume. Selecting
Piper downloads the chosen model if it is missing. To install the default
English voice separately:

```sh
bash install_piper.sh
```

Local-server mode is the default and reads credentials from `voice_cmd.py`.
Official-cloud mode requires initializing an email-code login in the menu and
only reaches a robot connected to the official Roborock cloud. Selecting the
transport does not migrate or re-onboard the robot.

### 5. Start the service

Start the REST API and monitor as separate processes:

```sh
.venv/bin/python -u voice_service.py --host 0.0.0.0 --port 8090
.venv/bin/python -u voice_service.py --monitor
```

Use one monitor process at a time. The API and monitor use a shared file lock
to serialize custom playback. Press Ctrl+C to stop a foreground process.
For API options, Home Assistant examples, and event details, see
[`VOICE-SERVICE.md`](VOICE-SERVICE.md).

## Configuration

### Voice sets

Each voice set has this layout:

```text
voice-sets/
├── active.txt
└── default/
    ├── clips/
    │   └── *.wav
    ├── events.json
    ├── rooms.json
    └── monitor.json
```

- `events.json` maps semantic events to audio, text, and AI output strategies.
- `rooms.json` contains room names, room-specific event overrides, and default
  TTS/AI settings.
- `monitor.json` controls optional telemetry triggers and obstacle confidence
  filtering.
- `active.txt` names the active voice set.

For each event or room, `strategy` is an ordered fallback list using
`audio`, `prewritten_tts`, and `ai_tts`. Audio and text variants are picked at
random. Per-entry `tts` and `ai` objects override voice-set defaults.

### TTS and AI settings

Piper is the local default. Configure a model by its `.onnx` path; the matching
`.onnx.json` voice metadata file should sit alongside it. Models are kept in
`/opt/kotikallio/data/roborock/tts/voices` by default and are not stored in Git.
Other Piper languages can be downloaded and selected per voice set, room, or
event.

For an OpenAI-compatible speech provider, a TTS entry can look like:

```json
{
  "engine": "openai-compatible",
  "base_url": "https://tts.example/v1",
  "key_env": "ROPSO_TTS_API_KEY",
  "model": "speech-model",
  "voice": "voice-name",
  "response_format": "wav"
}
```

The adapter posts to `{base_url}/audio/speech` and requires WAV output. AI text
generation has its own OpenAI-compatible chat-completions configuration. It
receives the event name and structured context, then passes the resulting text
to the selected TTS renderer. Use `key_env` for API keys where possible; setup
also supports storing a key in the owner-only voice-set configuration.

### Robot connection and volume

`/opt/kotikallio/data/roborock/voice-server.json` stores machine-level settings:

```json
{
  "transport": "local-server",
  "announcement_volume": 100
}
```

`ROPSO_DATA_DIR` can relocate this machine-level configuration and the cloud
session cache. It does not relocate the voice-set directory.

For local-server mode, retain `voice_cmd.py` alongside the code and protect it
from Git and other users. For cloud mode, the email-code login session is kept
in a separate owner-only file. The cloud transport uses reverse-engineered
Roborock APIs and has not been validated end to end here.

The configured announcement volume applies to the custom voice service. Each
custom message temporarily raises volume to that level, then returns to mute.
Monitor shutdown restores the volume recorded at startup; changing this value
does not change the robot's saved in-app volume.

## REST API overview

The API listens on port `8090` by default. Common routes:

| Route | Purpose |
|---|---|
| `GET /api/status` | Read robot status, volume, sound pack, and active set |
| `GET /api/volume`, `POST /api/volume` | Read or set speaker volume |
| `GET /api/sets` | List voice sets |
| `GET /api/sets/active` | Read the active voice set |
| `POST /api/sets/activate` | Switch the active voice set |
| `GET /api/events`, `GET /api/rooms` | Inspect active event and room settings |
| `GET /api/map/rooms` | Read current room IDs/names from the robot map |
| `POST /api/resolve` | Preview a resolution plan without robot playback |
| `POST /api/preview` | Return WAV for an event, clip, or text without robot I/O |
| `POST /api/speak` | Play one exact clip without volume management |
| `POST /api/play` | Play a clip or resolved event with volume management |
| `POST /api/announce` | Resolve and play an event with optional context |
| `PUT /api/events/{event}` | Update an event strategy |
| `PUT /api/rooms/{room_id}` | Update room name or room-specific strategies |

Example: preview a configured obstacle announcement to a local WAV file. This
may call the configured AI/TTS provider, but never connects to the robot:

```sh
curl -sS -X POST http://127.0.0.1:8090/api/preview \
  -H 'Content-Type: application/json' \
  -d '{"event":"obstacle_detected","context":{"description":"shoe","confidence":82}}' \
  -D preview.headers -o preview.wav
```

For AI strategies, `X-Ropso-Text` returns the generated text URL-encoded. The
full API and Home Assistant examples are in [`VOICE-SERVICE.md`](VOICE-SERVICE.md).

## Optional monitor events

In `monitor.json`, optional telemetry announcements are disabled by default:

- `battery_below`: percentage thresholds; each fires on a downward crossing
  and re-arms after the battery rises five points above it.
- `docked`: substitute a custom `docked` message for the usual charging cue.
- `charging_complete`: announce the transition to fully charged.
- `cleaning_progress`: area in square metres or elapsed minutes; each threshold
  fires once per job.
- `fan_power_changed`: announce reported fan-power changes during cleaning.
- `obstacle_min_confidence`: only emit map detections meeting this 0–100
  threshold. `0` includes detections even when the map has no confidence value.

Optional events need a matching `events.json` strategy. They wait behind normal
status/error announcements, are discarded during quiet hours, and use a bounded
queue. Repeated identical telemetry is coalesced; only the newest pending
fan-power update is kept.

## Technology and constraints

- **Device/API:** the current playback implementation targets the Roborock
  S6 MaxV (model `a10`) and its V1 `play_audio` RPC. Compatibility with other
  models is not established. MQTT messages use the device's V1 encryption and
  session data.
- **Voice pack:** custom announcements do not install or replace a voice pack
  or modify firmware. The installed pack remains unchanged during normal use;
  messages are sent temporarily through the robot's `play_audio` interface.
- **Stock announcements:** the monitor mutes between custom messages and raises
  volume only while playing. A stock English announcement can still overlap if
  the robot emits it during that short playback window; complete suppression is
  not guaranteed.
- **Dustbin sensor:** on this model, bin removal/attachment is not reported as
  an immediate latch event. Error 9 is usually observed when cleaning is
  attempted with the bin missing, or when the error clears after reattachment.
- **Polling:** status and map events are polled rather than pushed. Brief state
  changes can be missed, and the monitor can only announce causes exposed in
  robot status or map data.
- **Camera:** there is no live video integration, camera-frame input, or
  obstacle-photo retrieval in this project. AI sees structured map/status
  metadata only.
- **Cloud:** official Roborock cloud mode is experimental, relies on
  reverse-engineered behavior, and has not been tested end to end. The robot
  must be connected to the selected cloud for that transport to work.
- **Network/API security:** the REST service has no built-in authentication or
  TLS and defaults to binding on `0.0.0.0`. Keep it on a trusted LAN or protect
  it with a firewall/reverse proxy; do not expose it directly to the Internet.
- **External providers:** AI sends event context to its configured chat
  endpoint; online speech rendering sends the final text to its configured TTS
  endpoint. Piper runs locally. Provider latency or failure can delay or skip
  a spoken event.

## Repository map

| File | Role |
|---|---|
| `voice_service.py` | REST API and robot event/map monitor |
| `ropso.py` | Encrypted V1 audio and MQTT transport |
| `rooms.py` | Voice-set, room, event, and strategy resolver |
| `tts.py` | AI text generation and TTS rendering adapters |
| `optional_events.py` | Opt-in status thresholds and triggers |
| `server_config.py` | Transport, volume, cloud-session, and playback-lock settings |
| `server_setup.py` | Interactive voice-set and server configuration menu |
| `setup.sh` | Virtualenv bootstrap and dependency installation |
| `install_piper.sh` | Piper voice model installation |
| `examples/voice-set/` | Starter JSON templates |
| `VOICE-SERVICE.md` | Detailed API, Home Assistant, and runtime documentation |
