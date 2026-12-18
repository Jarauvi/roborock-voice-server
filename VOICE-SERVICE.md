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
| GET | /api/events | – | unified event strategy configuration |
| GET | /api/rooms | – | active voice set's room configuration |
| GET | /api/map/rooms | – | current map room IDs and detected names |
| POST | /api/resolve | `{"event": "...", "context": {...}}` | resolve a strategy without playing audio |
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

```json
{
  "default_tts": {"engine": "piper-local", "voice": "fi_FI-harri"},
  "default_ai": {
    "engine": "openai-compatible",
    "url": "https://example.invalid/v1/chat/completions",
    "key_env": "ROPSO_AI_KEY",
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
