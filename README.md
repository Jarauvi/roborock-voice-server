# 🔊 Roborock Voice Server

[![MIT License](https://img.shields.io/github/license/Jarauvi/roborock-voice-server?label=license)](LICENSE)
[![Latest release](https://img.shields.io/github/v/release/Jarauvi/roborock-voice-server?display_name=tag)](https://github.com/Jarauvi/roborock-voice-server/releases/latest)
[![Release date](https://img.shields.io/github/release-date/Jarauvi/roborock-voice-server)](https://github.com/Jarauvi/roborock-voice-server/releases)
[![Python 3.13+](https://img.shields.io/badge/python-3.13%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Platforms](https://img.shields.io/badge/platforms-Linux%20%7C%20Windows%20%7C%20Docker-2496ED?logo=docker&logoColor=white)](#-get-started)
[![GitHub stars](https://img.shields.io/github/stars/Jarauvi/roborock-voice-server?style=social)](https://github.com/Jarauvi/roborock-voice-server/stargazers)
[![Last commit](https://img.shields.io/github/last-commit/Jarauvi/roborock-voice-server)](https://github.com/Jarauvi/roborock-voice-server/commits/main)

<p align="center">
  <img src="docs/assets/roborock-voice-server-banner.png" alt="A robot vacuum with teal sound waves, representing custom voice announcements">
</p>

Give a Roborock vacuum a custom voice—and an occasional sarcastic comment about its
working conditions or your items on the floor. **Roborock Voice Server** listens for robot events and
plays announcements from WAV clips, prewritten TTS lines, or AI generated
speech. It runs alongside the robot connection; it does not
replace the installed voice pack or change firmware. The monitor tries to mute
the robot's stock voice between announcements, then temporarily raises the
volume to play custom messages. Some stock prompts may still be heard during
robot transitions.

> [!NOTE]
> Tested with the Roborock S6 MaxV (protocol model a10). Other models may also
> work, but have not been verified. Local Roborock server mode is the primary
> connection; official cloud mode is experimental and has not been validated
> end to end.

## ✨ What it can do

- 🧹 Announce cleaning, pause and resume, navigation, completion, charging,
  supported errors, and dustbin transitions.
- 👀 **Object detection is supported:** during cleaning, map reports can produce
  `obstacle_detected` events with object type, description, and confidence when
  available. Announcements are optional and disabled by default; enable them
  when you want commentary on cables, shoes, and other floor-level plot twists.
- 🗺️ Use map data for room changes and inferred room completion during
  selected-room cleaning.
- 🗣️ Choose among random WAV, TTS, and AI prompt variants. The fixed fallback
  order is **AI → TTS → audio**; unavailable providers and render failures fall
  through to the next configured source. Even AI has an understudy.
- 🌍 Give rooms custom names and messages.
- 🤖 Use local Piper speech by default, or configure Mistral Voxtral, ElevenLabs,
  Azure Speech, or an OpenAI-compatible speech endpoint. Provider-specific voice
  controls live in `settings.json`.
- 🔔 Enable optional battery, docking, charging, cleaning milestone, fan power,
  obstacle, and consumable maintenance announcements. Maintenance thresholds
  cover brush, filter, and sensor life; all optional events are disabled by default.
- 💭 Opt into random idle monologues during cleaning. AI can remember recent
  robot events and make location-aware callbacks; both features are off by default.
- 🔌 Inspect and resolve events, preview speech without robot playback, and
  request announcements through a REST API. Home Assistant automations can
  call that API.
- 🔉 Set announcement volume from 0 to 100. Monitor mode mutes the robot between
  custom announcements and restores its starting volume when it shuts down.
- 🐳 Run with Docker Compose or install natively on Linux and Windows.

## 🧭 How it works

```mermaid
flowchart TD
    ROBOT[🤖 Roborock<br/>status and map] --> MONITOR[📡 Event monitor]
    HA[🏠 Home Assistant automation] --> API[🌐 REST API]
    CLIENT[🧰 Other REST client] --> API
    MONITOR --> RESOLVE[🧩 Event and room resolver]
    API --> RESOLVE
    RESOLVE --> AI[✨ AI text generator]
    RESOLVE --> TEXT[📝 Prewritten TTS line]
    RESOLVE --> WAV[🎙️ WAV clip]
    AI --> SPEECH[🗣️ Speech renderer]
    TEXT --> SPEECH
    SPEECH --> ENCODE[🔐 Encode for robot playback]
    WAV --> ENCODE
    ENCODE --> ROBOT
```

The monitor uses status and map information exposed by the Roborock connection.
When enabled, object announcements use map detections; the service does not
access the live camera feed or fetch obstacle photos. It can only comment on
detections the map data actually reports. Audio is encoded and sent through the
robot protocol.

## 🚀 Get started

### Choose a deployment

| Deployment | Requirements | Setup |
| --- | --- | --- |
| Linux | Python 3.13 | `./setup.sh`, then `./start.sh` |
| Windows 10/11 | Python 3.13 | `setup.bat`, then `start.bat` |
| Docker | Docker Engine and Compose | Run the setup profile, then start the services |

Native setup creates or upgrades the virtual environment to Python 3.13 and
reinstalls the project dependencies automatically. Piper and its selected
voice model can also be installed from the setup menu. A few answers, one
setup run, and the robot can get back to its important dust-related business.
Choose **Select active voice set** in the setup menu to switch between the
bundled English default and any existing custom sets.

#### Linux

```sh
./setup.sh
./start.sh
```

Stop both API and monitor processes with `./stop.sh`. Logs and process IDs are
stored in the data directory.

#### Windows

Run `setup.bat`, then `start.bat`. Use `stop.bat` to stop the API and monitor.

#### Docker Compose

```sh
docker compose --profile setup run --rm setup
docker compose up -d
```

The API is published on port `8090`. Stop the services with
`docker compose down`. Compose persists server data in `data/` and voice sets
in `voice-sets/`.

### Configure Roborock access

The guided setup asks for the connection mode and robot credentials. Both
connection modes require the robot's **local key** and **DUID/device ID**.

For **local server mode**, enter the server base URL, protocol login email, and
six digit PIN configured in its `/admin` page under **Protocol Auth**. The
server's admin password is only for signing in to that page; it is not the
protocol PIN. The local key and DUID are shown under **Inventory**. The local
key is not a Miio token.

For **official cloud mode**, setup requests your Roborock account email and a
one time code. You still need the local key and DUID from the local server's
**Inventory** page.

Treat the local key, login details, and provider API keys as secrets. Setup
stores robot credentials and sessions in the private data directory.

## ⚙️ Configure the voice

The tracked English starter set is in [`voice-sets/default/`](voice-sets/default/).
Setup copies it into the active runtime voice sets directory when needed. Your
runtime set has this layout:

```text
voice-sets/
├── active.txt
└── default/
    ├── clips/       # Optional WAV files
    ├── events.json
    ├── rooms.json
    └── settings.json
```

Each JSON file has a distinct role:

| File | Configure |
| --- | --- |
| [`settings.json`](voice-sets/default/settings.json) | Shared speech and AI providers, system prompt, and generic fallback prompt |
| [`events.json`](voice-sets/default/events.json) | Event output variants, AI prompts, optional triggers, and obstacle types |
| [`rooms.json`](voice-sets/default/rooms.json) | Room names and room specific output overrides |

Each event or room output can contain `audio`, `tts`, and `ai` arrays. The
resolver tries them in the fixed AI → TTS → audio order. The English default
includes an AI prompt and witty TTS lines for every event output. AI generation
is disabled until you configure a provider; Piper speech is configured by
default. The prompts know the event, so the robot needn't announce `error17`
like it's reading a spreadsheet aloud.

Edit the JSON directly to customize messages. The setup menu configures
providers and optional triggers, but does not edit prompts. See the
[voice set guide](examples/voice-set/README.md) and the
[complete JSON reference](examples/voice-set/JSON-REFERENCE.md).

Check a voice set before deployment with `python check_voice_set.py [set]`.
It checks JSON structure, room IDs, referenced and unreferenced WAVs, audio
choices, and WAV readability without contacting or playing audio on a robot.
Add `--encode` to also run each referenced clip through the local Roborock
encoder and check that it fits the protocol payload limit.

The optional [`audio.csv`](audio.csv) is a phrase catalog for manual batch WAV
generation. Generated WAV files are user assets and are not bundled.

## 🔌 REST API and Home Assistant

The API can inspect event and room settings, resolve an event without playback,
render a WAV preview, play a clip, or request a semantic announcement. Enable
`obstacle_detected` in `events.json` before previewing that event. A preview
renders speech without connecting to or playing on the robot:

```sh
curl -sS -X POST http://localhost:8090/api/preview \
  -H 'Content-Type: application/json' \
  -d '{"event":"obstacle_detected","context":{"description":"shoe","confidence":82}}' \
  -o preview.wav
```

Home Assistant automations can call the REST API to play events, clips, change
the active voice set, or set volume. The service does not subscribe to Home
Assistant entity states. See the [API and Home Assistant guide](VOICE-SERVICE.md)
for endpoint details and automation examples. The preview endpoint lets you
check the line before asking the robot to deliver it to the room.

## 🔒 Data and privacy

Robot credentials and cached sessions are stored under `data/`. Provider API
keys are stored with the voice set's `settings.json`; protect that directory.
When AI or hosted TTS is enabled, the configured provider receives the text or
context needed to generate the announcement.

Runtime locations can be changed with environment variables:

| Variable | Default | Contents |
| --- | --- | --- |
| `ROBOROCK_VOICE_DATA_DIR` | `./data` | Credentials, sessions, Piper models, logs, and process IDs |
| `ROBOROCK_VOICE_SETS_DIR` | `./voice-sets` | Active set, JSON configuration, and WAV clips |
| `ROBOROCK_VOICE_PIPER_DATA_DIR` | `./data/tts/voices` | Downloaded Piper voice models |
| `ROBOROCK_VOICE_VENV_DIR` | `./.venv` | Native Python environment |

## ⚠️ Constraints

- This is a companion service, not a replacement voice pack. Robot firmware may
  still play its own prompts; occasionally it insists on having the last word.
  Timing and interruption depend on the robot.
- Event and map details are limited to what the Roborock connection exposes.
- Roborock voice messages are limited to about 10 seconds. Longer WAV or TTS
  output is sped up to fit, so long announcements may sound faster.
- Live camera access is unavailable through this integration.
- Official cloud mode remains experimental; local server mode is the primary
  supported path.
- Run only one monitor process per robot.

## 📄 License

Original Roborock Voice Server code and documentation are licensed under MIT;
see [`LICENSE`](LICENSE). Third-party dependencies and voice models keep their
own licenses. In particular, Piper is GPL-3.0-or-later, and the default Piper
voice has separate model terms. See [third-party notices](THIRD-PARTY-NOTICES.md)
before redistributing an installation or container.

## 📚 More information

- [Voice set examples](examples/voice-set/README.md)
- [JSON field reference](examples/voice-set/JSON-REFERENCE.md)
- [REST API and Home Assistant guide](VOICE-SERVICE.md)
- [Feature ideas](IDEAS.md)

## 🛠️ Development

The service has been manually tested with the Roborock S6 MaxV. There is no
automated hardware playback test; behavior on other models depends on their
protocol and firmware.

The automated suite exercises configuration, event detection, map interpretation,
memory, TTS adapters, API preview and playback preparation. Robot RPCs are mocked;
tests do not connect to a vacuum or transmit audio. Small audio fixtures are
generated in temporary files, so the suite does not need a voice pack.

```sh
python -m venv .venv
.venv/bin/pip install -r requirements-test.txt
.venv/bin/python -m coverage run -m unittest discover -s . -p 'test_*.py'
.venv/bin/python -m coverage report
```

Coverage includes branch coverage for the service and core modules. The report
fails below the configured 75% threshold. Use `python -m unittest discover -s .
-p 'test_*.py'` to run the same offline tests without collecting coverage.
