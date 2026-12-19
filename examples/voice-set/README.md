# Voice-set configuration

For the complete field-by-field schema, provider options, trigger behavior, prompt precedence, and examples, see [JSON-REFERENCE.md](JSON-REFERENCE.md).

Each voice set has one job per JSON file:

- `settings.json` selects the shared TTS engine and optional AI text generator.
- `events.json` maps native event names to output, with optional trigger
  settings and obstacle-specific variants.
- `rooms.json` maps room IDs to names and room-specific event overrides.

The setup script installs these templates automatically. Event outputs can
choose a random WAV or text variant and list an ordered `strategy` fallback.
`audio.csv` is an English phrase catalog for optional batch WAV generation.
For rows whose first column ends in `.wav`, use column one as the output
filename and column two as the text in any cloud TTS batch tool. Export the
WAVs into the active set's `clips/` folder, then run `sync_csv.py` to register
available clips and text alternatives. Rows without a `.wav` filename are
room and obstacle text variants for TTS. The CSV contains source text only;
generated audio is not bundled.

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
        "texts": ["I spotted an obstacle and am going around it. You're welcome."]
      },
      "by_type": {
        "type_3": {"strategy": ["ai_tts"], "audio": [], "texts": []},
        "cable": {"strategy": ["prewritten_tts"], "audio": [], "texts": ["Cable ahead. I'll avoid it; untangling myself is not in my contract."]}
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
          "texts": ["New room, same dust. My work here is never done."]
        },
        "room_cleaned": {
          "strategy": ["ai_tts", "prewritten_tts"],
          "audio": [],
          "texts": ["The room appears clean. The dust has been formally evicted."]
        }
      }
    }
  }
}
```

An absent room override falls back to the matching event entry in
`events.json`. Speech and AI provider configuration is shared through
`settings.json`; an entry can use `tts` or `ai` to override provider settings or
prompts for that event. Built-in event prompts apply automatically when no
custom `ai.prompt_template` is present.

During segment (selected-room) cleaning, a change in the detected room emits
`room_cleaned` for the previous room. This is inferred from location changes,
not a definitive device completion signal. The final room may have no
following transition.

Use `POST /api/resolve` to inspect event and obstacle selection without
connecting to the robot or playing audio.
