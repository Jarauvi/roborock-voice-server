# 🔊 Roborock Voice Server

Custom spoken announcements for Roborock vacuum robots. Route robot events and
map context to recorded audio, prewritten TTS, or AI-generated speech—without
replacing the robot’s installed voice pack or modifying its firmware.

> [!NOTE]
> The current integration targets the Roborock S6 MaxV (protocol model a10).
> Local-server mode is the primary connection; official-cloud mode is
> experimental and has not been validated end to end.

## ✨ Features

- 🧹 **Robot events:** cleaning, pause/resume, navigation, completion, charging,
  supported errors, and dustbin transitions.
- 🗺️ **Map context:** room changes and detected objects, including available
  object type, description, and confidence values.
- 🎙️ **Three speech sources:** random prerecorded WAV variants, random
  prewritten TTS lines, or AI-written text rendered through a TTS engine.
- 🧩 **Fallback strategies:** order the speech sources per event or room.
- 🌍 **Room customization:** map room IDs to names and room-specific messages.
- 🤖 **Speech engines:** local Piper TTS by default, or an OpenAI-compatible
  speech API. AI text generation is configured separately.
- 🔔 **Optional triggers:** battery thresholds, docking, charge completion,
  cleaning milestones, fan-power changes, and obstacle confidence. Disabled by
  default.
- 🔌 **REST API:** inspect, resolve, preview, configure, and request messages.
- 🔉 **Volume control:** set announcement volume from 0 to 100. The monitor
  mutes the robot between custom messages and restores its starting volume on
  shutdown.
- 🐳 **Docker and Compose** deployment, plus 🪟 Windows setup/start/stop scripts.

## 🧭 How it works

```mermaid
flowchart TD
    ROBOT[🤖 Roborock robot<br/>status and map events] --> MONITOR[📡 Event monitor]
    CLIENT[🏠 Home Assistant or REST client] --> API[🌐 REST API]
    MONITOR --> RESOLVER[🧩 Event and room resolver]
    API --> RESOLVER
    RESOLVER -->|recording| WAV[🎙️ Random WAV variant]
    RESOLVER -->|prewritten text| TTS[🗣️ TTS renderer]
    RESOLVER -->|context| AI[✨ AI text generator]
    AI --> TTS
    WAV --> ENCODE[🔐 Convert and encode audio]
    TTS --> ENCODE
    ENCODE --> PLAY[📨 Encrypted play_audio over MQTT]
    PLAY --> ROBOT
```

The monitor reads events and map data available from the Roborock connection.
It does not fetch obstacle photos or provide live camera frames. Audio is
converted to mono Ogg/Vorbis and sent through the robot protocol. Message size
limits can require longer clips to be sped up or reduced in quality.

## 🚀 Install

### Requirements

- Linux (ARM64 or x86_64) or Windows 10/11, with Python 3.11.
- Docker Engine with Docker Compose for container deployment.
- Network access to the selected Roborock MQTT service.
- Local-server credentials in `voice_cmd.py` for local-server mode. This
  private file is not included and must never be committed.

### Linux

From the project directory, run the single setup command:

```sh
./setup.sh
```

The installer creates a virtual environment, installs all packages from
`requirements.txt`, creates a starter voice set from the bundled templates,
and opens the guided configuration menu. Select Piper to automatically
download its package and chosen voice model. The setup menu configures
connection mode, TTS, optional AI/TTS, optional triggers, and volume. No manual
copying of templates or separate Piper installation is required.

Start and stop the API and monitor together:

```sh
./start.sh
./stop.sh
```

Logs and PID files are stored under the configured data directory.

### Windows

Run `setup.bat` from the project directory. It creates `.venv`, installs the
requirements, bootstraps the starter voice set, and opens the same setup menu.
Use `start.bat` and `stop.bat` to control the API and monitor processes.

### Docker

Place the private `voice_cmd.py` in the project directory, then run:

```sh
docker compose --profile setup run --rm setup
docker compose up -d
docker compose down
```

The setup service runs the guided configuration. The API and monitor share
persistent `data/` and `voice-sets/` folders. Port 8090 is published for the
REST API. Piper models and cloud login data persist in `data/`.

## ⚙️ Configuration

The setup menu covers transport, cloud login, announcement volume, default
speech renderer, AI text generation, and optional monitor events. Event and
room mappings remain editable JSON files in the active voice set:

```text
voice-sets/
├── active.txt
└── default/
    ├── clips/       # Add WAV files here
    ├── events.json
    ├── monitor.json
    └── rooms.json
```

The installer creates these files from `examples/voice-set/`. Edit the JSON
configuration to map event names and room IDs to audio filenames, text options,
AI context, and fallback order. See [the configuration examples](examples/voice-set/README.md)
and [service/API guide](VOICE-SERVICE.md).

Runtime files default to folders inside the project directory and can be
relocated with environment variables:

| Variable | Default | Contents |
| --- | --- | --- |
| `ROBOROCK_VOICE_DATA_DIR` | `./data` | server settings, cloud session, Piper models, logs and PID files |
| `ROBOROCK_VOICE_SETS_DIR` | `./voice-sets` | active voice set and WAV clips |
| `ROBOROCK_VOICE_PIPER_DATA_DIR` | `./data/tts/voices` | downloaded Piper voice models |
| `ROBOROCK_VOICE_VENV_DIR` | `./.venv` | Python virtual environment used by scripts |

Set these variables before setup/start/stop to use other locations. Docker
mounts `./data` and `./voice-sets` into the containers by default.

## 🔒 Connection and privacy

Local-server mode uses the private `voice_cmd.py` module and the supported
Roborock protocol. Official-cloud mode stores its login session in the data
folder. Keep the data folder private. AI and hosted TTS providers receive event
text/context or generated speech requests according to their respective
configuration.

## 🧱 Constraints

- Custom announcements are a companion service, not a replacement voice pack.
- Robot firmware still speaks its native prompts in some cases; playback
  interruption and timing depend on robot behavior.
- Object and room information is limited to data exposed by the server.
- The service does not access the live camera feed.
- Local-server credentials and device-specific keys must be supplied by the
  operator; they are not shipped here.
- Keep one monitor process running per robot.

## 🛠️ Development

The service has no automated hardware playback check. The current target is an
S6 MaxV; behavior on other models depends on their protocol and firmware.
