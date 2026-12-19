# roborock-voice-server

Local Finnish voice announcements for Roborock S6 MaxV (a10) via MQTT, with
selectable local-server or official Roborock cloud transport — no firmware changes.

- `voice_service.py` — REST API (:8090) + `--monitor` event announcements
- `ropso.py` — V1 `play_audio` client over local-server or Roborock-cloud MQTT
- `server_config.py` — private transport, cloud-session, and announcement-volume settings
- `prompts.py` — robot status/error → semantic event mapping
- `map_events.py` — live map changes → room/object announcements with structured context
- `optional_events.py` — opt-in battery, charging, cleaning-progress, and fan-power events
- per-set `monitor.json` — optional telemetry triggers (all off unless enabled)
- `rooms.py` — shared audio / prewritten TTS / AI+TTS resolver for events and rooms
- `tts.py` — separate AI text-generation and local Piper / OpenAI-compatible TTS adapters
- `install_piper.sh` — provision Piper and the default English voice in the service environment
- `requirements.txt` — complete runtime and local Piper dependency set
- `setup.sh` — create/use a virtualenv, install project dependencies, and open the setup menu
- `server_setup.py` — interactive TTS, AI, and optional monitor-event configuration menu
- `VOICE-SERVICE.md` — API reference, Home Assistant `rest_command` YAML, systemd units, mute protocol
- `audio_fi.csv` — transcriptions for the 96-clip Finnish set
- voice sets (wav + events.json + clips.json) live in `/opt/kotikallio/data/roborock/voice-sets/<set>/`

Run the bootstrap and setup menu with:

```sh
./setup.sh
```

It creates `.venv` using Python 3.11 when needed, installs every dependency in
`requirements.txt` into that environment, then opens the configuration menu.
Set `ROPSO_VENV_DIR` to use an existing service virtualenv or a different
location; set `ROPSO_BOOTSTRAP_PYTHON` to choose another Python executable for
creating a new one. Rerunning `setup.sh` ensures the requirements are installed
in the selected environment.
The private `voice_cmd.py` (credentials) is gitignored — copy it from the
original workspace, never commit it.

Note: the running service still executes from `~/ropso-voice-pack` (where the
venv and the private `voice_cmd.py` live). This repo is the clean, shareable
source; `./setup.sh` creates or provisions its selected venv. Copy
`voice_cmd.py` from the original workspace before starting the service.
