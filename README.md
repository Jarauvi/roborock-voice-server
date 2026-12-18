# roborock-voice-server

Local Finnish voice announcements for Roborock S6 MaxV (a10) via the
local_roborock_server MQTT bridge — no cloud, no firmware changes.

- `voice_service.py` — REST API (:8090) + `--monitor` event announcements
- `ropso.py` — V1 `play_audio` voice-message client (cipher suite 1, Ogg Vorbis, 64 KiB limit handling)
- `prompts.py` — state/error → event mapping (incl. bin attach/remove via error 9, goto arrival, room complete)
- `VOICE-SERVICE.md` — API reference, Home Assistant `rest_command` YAML, systemd units, mute protocol
- `audio_fi.csv` — transcriptions for the 96-clip Finnish set
- voice sets (wav + events.json + clips.json) live in `/opt/kotikallio/data/roborock/voice-sets/<set>/`

Setup: python3.11 venv with python-roborock, aiomqtt, pycryptodome,
imageio-ffmpeg, aiohttp. The private `voice_cmd.py` (credentials) is gitignored —
copy it from the original workspace, never commit it.

Note: the running service still executes from `~/ropso-voice-pack` (where the
venv and the private `voice_cmd.py` live). This repo is the clean, shareable
source; to run from here, create `.venv`, install deps, and copy `voice_cmd.py`
from the original workspace.
