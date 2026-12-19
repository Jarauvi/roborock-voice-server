# Voice-set configuration

Each voice set has one job per JSON file:

- `settings.json` selects the shared TTS engine and optional AI text generator.
- `events.json` maps native event names to output, with optional trigger
  settings and obstacle-specific variants.
- `rooms.json` maps room IDs to names and room-specific event overrides.

The setup script installs these templates automatically. Event outputs can
choose a random WAV or text variant and list an ordered `strategy` fallback.
`audio_fi.csv` is the event and clip catalog; `sync_csv.py` copies its
transcriptions and WAV mappings into the selected active voice set.

## Obstacle variants

Object-specific messages live under the generic `obstacle_detected` event. The
resolver tries the numeric type key, then the official object-name slug, then
the default output:

```json
{
  "events": {
    "obstacle_detected": {
      "minimum_confidence": 0,
      "default": {
        "strategy": ["prewritten_tts", "ai_tts"],
        "audio": [],
        "texts": ["I noticed an object and will avoid it."]
      },
      "by_type": {
        "type_3": {"strategy": ["ai_tts"], "audio": [], "texts": []},
        "cable": {"strategy": ["prewritten_tts"], "audio": [], "texts": ["A cable is in my way."]}
      }
    }
  }
}
```

## Room overrides

Room names and overrides belong only in `rooms.json`:

```json
{
  "rooms": {
    "22125": {
      "name": "Kitchen",
      "events": {
        "room_entered": {
          "strategy": ["audio", "prewritten_tts"],
          "audio": ["kitchen.wav"],
          "texts": ["I'm entering the kitchen."]
        }
      }
    }
  }
}
```

An absent room override falls back to the matching event entry in
`events.json`. Speech and AI provider configuration is shared through
`settings.json`; an event entry may override it with `tts` or `ai` only when a
specific event needs a different provider.

Use `POST /api/resolve` to inspect event and obstacle selection without
connecting to the robot or playing audio.
