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
- 🗺️ **Map context:** room changes, inferred room completion during selected-room
  cleaning, and detected objects with available type, description, and confidence.
- 🎙️ **Three speech sources:** random prerecorded WAV variants, random
  prewritten TTS lines, or event-aware AI text rendered through a TTS engine.
- 🧩 **Fallback order:** AI, then prewritten TTS, then audio; unavailable or
  failed outputs fall through to the next configured source.
- 🌍 **Room customization:** map room IDs to names and room-specific messages.
- 🤖 **Speech and AI providers:** local Piper TTS by default, or compatible
  speech/chat APIs and Mistral Voxtral TTS configured by endpoint and model.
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
- The connection credentials described below. Both connection modes need the
  robot's local key and device ID (DUID).

### Roborock credentials

For **local-server mode**, collect these from the Roborock Local Server you
already configured:

| Setup asks for | Where to find it |
| --- | --- |
| Local Roborock server base URL | The server address you use to reach its API, for example `https://roborock.example.net`. Enter the base address, without `/admin`. |
| Local protocol login email and six-digit PIN | Sign in to the server's `/admin` page with its admin password, then open **Protocol Auth**. Use the protocol email and PIN configured there. These are not email verification credentials. |
| Robot local key and DUID | In `/admin`, open **Inventory**, select the robot, and copy its `local_key` and DUID/device ID. They are shown with the robot's inventory details. |

The **admin password** only signs you in to the admin page; it is not entered
into this service. The **local protocol PIN** is also separate from the robot
local key. The key is not a Miio token. Treat the local key as a secret and do
not share it publicly.

For **official-cloud mode**, setup asks for your Roborock account email and a
one-time code sent to that email. You still need the robot's local key and DUID
from the local server's `/admin` → **Inventory** page. The cloud login does not
provide those device credentials.

### Linux

From the project directory, run the single setup command:

```sh
./setup.sh
```

The installer creates a virtual environment, installs all packages from
`requirements.txt`, creates a starter voice set from the bundled templates,
and opens the guided configuration menu. To initialize local-server login,
enter the local Roborock server URL, protocol login email, and six-digit PIN
configured on that server; this flow does not send an email. Use its HTTPS URL
(for example, `https://api-roborock.example.net`); if you enter only a hostname,
setup assumes HTTPS. Official-cloud login separately sends an email code. Then choose
**Configure robot device credentials** and enter the robot's local key and DUID.
Setup saves them privately under `data/`; no
`voice_cmd.py` needs to be created or copied. Select Piper to automatically
download its package and chosen voice model. The setup menu also configures
connection mode, TTS, optional AI/TTS, optional triggers, and volume.

Get the local key and DUID from the configured Roborock server or device
configuration. The email login does not supply the local key.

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

```sh
docker compose --profile setup run --rm setup
docker compose up -d
docker compose down
```

The setup service runs the guided configuration, including account login and
prompted robot credentials. It writes credentials and sessions into the
persistent `data/` volume. The API and monitor share `data/` and `voice-sets/`.
Port 8090 is published for the REST API.

## ⚙️ Configuration

The setup menu covers transport, cloud login, announcement volume, shared
speech and AI providers, and optional triggers. Event and room mappings remain
editable JSON files in the active voice set:

```text
voice-sets/
├── active.txt
└── default/
    ├── clips/       # Add WAV files here
    ├── events.json
    ├── rooms.json
    └── settings.json
```

The installer creates these files from the tracked `voice-sets/default/`
template. Every default event output includes an AI prompt as well as English
TTS lines; AI stays disabled until a provider is configured. Edit the JSON
configuration to map event names and room IDs to audio filenames, text options,
and AI prompts. See [the configuration examples](examples/voice-set/README.md)
and [service/API guide](VOICE-SERVICE.md).
For every JSON field, its defaults, and override behavior, see the
[voice-set JSON reference](examples/voice-set/JSON-REFERENCE.md).

The optional [audio.csv](audio.csv) lists English phrases and target WAV names
for manual batch synthesis with a cloud TTS tool. Generated WAVs are user
assets and are not included in the repository.

Runtime files default to folders inside the project directory and can be
relocated with environment variables:

| Variable | Default | Contents |
| --- | --- | --- |
| `ROBOROCK_VOICE_DATA_DIR` | `./data` | server settings, private credentials and sessions, Piper models, logs and PID files |
| `ROBOROCK_VOICE_SETS_DIR` | `./voice-sets` | active voice set and WAV clips |
| `ROBOROCK_VOICE_PIPER_DATA_DIR` | `./data/tts/voices` | downloaded Piper voice models |
| `ROBOROCK_VOICE_VENV_DIR` | `./.venv` | Python virtual environment used by scripts |

Set these variables before setup/start/stop to use other locations. Docker
mounts `./data` and `./voice-sets` into the containers by default.

## 🔒 Connection and privacy

Setup prompts for a Roborock email login and the device local key and DUID.
It stores the credentials in `data/robot-credentials.json` and caches the
connection session in `data/local-server-session.pkl` or
`data/official-cloud-session.pkl`. POSIX installs create these files with
owner-only permissions; on Windows, access follows the `data/` folder ACL.
Keep the data folder private. AI and hosted TTS providers receive event
text/context or generated speech requests according to their respective
configuration.

## 🧱 Constraints

- Custom announcements are a companion service, not a replacement voice pack.
- Robot firmware still speaks its native prompts in some cases; playback
  interruption and timing depend on robot behavior.
- Object and room information is limited to data exposed by the server.
- The service does not access the live camera feed.
- The operator supplies the robot local key and DUID during setup; they are
  not shipped with the project.
- Keep one monitor process running per robot.

## 🛠️ Development

The service has no automated hardware playback check. The current target is an
S6 MaxV; behavior on other models depends on their protocol and firmware.
