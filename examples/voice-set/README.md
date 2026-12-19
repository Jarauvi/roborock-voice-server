# Example voice-set configuration

These are templates for a voice set's `events.json`, `rooms.json`, and
`monitor.json`. They are not installed or activated automatically. Copy them
into an existing voice-set directory only after replacing the example room ID,
WAV names, and AI endpoint with values that exist in your setup. The rooms
template uses the provisioned English Piper model as its default renderer;
`bash install_piper.sh` installs Piper and downloads that model. Change the
`tts.voice` path to any other downloaded language model when desired.

`events.json` contains event-key entries. `rooms.json` contains defaults plus
room mappings; room-level `events` can override the room's general announcement
for a specific event. `monitor.json` controls which telemetry-derived events
are emitted and is disabled by default. The strategy list is tried from left to
right, and each configured audio or text variant is selected randomly.

To inspect a resolution without connecting to the robot or playing audio, use
the service's existing dry-run endpoint after installing a configuration:

```sh
curl -sS -X POST http://127.0.0.1:8090/api/resolve \
  -H 'Content-Type: application/json' \
  -d '{"event":"obstacle_detected","context":{"type":3,"description":"poop","confidence":87}}'
```

For a room-specific resolution, include `room_id`, for example:

```sh
curl -sS -X POST http://127.0.0.1:8090/api/resolve \
  -H 'Content-Type: application/json' \
  -d '{"event":"room_entered","room_id":22125,"context":{}}'
```

The AI example uses a placeholder URL, and the Piper model path is also a
placeholder. The resolver can show which strategy it selects without invoking
either service; actual speech generation requires valid provider settings.
