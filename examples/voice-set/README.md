# Voice-set configuration

For the complete field-by-field schema, provider options, trigger behavior, output fallback, and prompt editing, see [JSON-REFERENCE.md](JSON-REFERENCE.md).

Each voice set has one job per JSON file:

- `settings.json` selects shared speech and AI providers and contains the shared
  AI system and fallback prompts.
- `events.json` maps native event names to output, with optional trigger
  settings, obstacle-specific variants, and idle monologue settings.
- `rooms.json` maps room IDs to names and room-specific event output overrides.

The setup script installs these templates automatically. The default example
uses English TTS variants and lively AI prompts; its audio lists are empty, so
it does not depend on bundled WAV clips. Event outputs can provide random WAV,
TTS text, and AI prompt variants. The resolver always tries AI, then TTS, then
audio, skipping unavailable providers or missing files.
`audio.csv` is an English phrase catalog for optional batch WAV generation.
For rows whose first column ends in `.wav`, use column one as the output
filename and column two as the text in any cloud TTS batch tool. Export the
WAVs into the active set's `clips/` folder, then run `sync_csv.py` to register
available clips and text alternatives. Rows without a `.wav` filename are
room and obstacle text variants for TTS. The CSV contains source text only;
generated audio is not bundled.

## Obstacle variants

Object-specific messages live under the generic `obstacle_detected` event.
Map support is built in, but announcements are disabled in the default set.
Set `enabled` to `true` to opt in. The resolver tries the numeric type key,
then the official object-name slug, then the default output:

```json
{
  "events": {
    "obstacle_detected": {
      "enabled": true,
      "minimum_confidence": 0,
      "default": {
        "audio": [],
        "tts": ["I spotted an obstacle and am going around it. You're welcome."],
        "ai": ["Name only the detected object, then add a dry little observation. Do not claim you avoided it. Context: {context}"]
      },
      "by_type": {
        "type_3": {"audio": [], "tts": [], "ai": ["Describe only the obstacle in context, with a dry little quip. Context: {context}"]},
        "cable": {"audio": [], "tts": ["Cable ahead. I'll avoid it; untangling myself is not in my contract."], "ai": ["Name the cable as the detected obstacle and add a dry quip. Do not claim you avoided it. Context: {context}"]}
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
          "audio": ["kitchen.wav"],
          "tts": ["New room, same dust. My work here is never done."],
          "ai": ["Announce entering {room_name} with a dry little welcome. Context: {context}"]
        },
        "room_cleaned": {
          "audio": [],
          "tts": ["The room appears clean. The dust has been formally evicted."],
          "ai": ["Say the previous room appears clean, not definitively complete. Use its name from context and add a dry quip. Context: {context}"]
        },
        "idle_monologue": {
          "audio": [],
          "tts": ["The kitchen is quiet. Even the kettle has stopped gossiping."],
          "ai": ["Offer a short, witty idle thought inspired by {room_name}. Mention it naturally, but invent no room details. Context: {context}"]
        }
      }
    }
  }
}
```

An absent room override falls back to the matching event entry in
`events.json`. Speech and AI provider configuration is shared through
`settings.json`. Edit event and room prompt arrays directly in these JSON files;
the setup menu configures providers but does not edit prompts.

`audio.csv` can also add room-specific idle TTS choices with keys such as
`room_22125_idle_monologue`. Use a room ID that exists in `rooms.json` before
running `sync_csv.py`.

During segment (selected-room) cleaning, a change in the detected room emits
`room_cleaned` for the previous room. This is inferred from location changes,
not a definitive device completion signal. The final room may have no
following transition.

Use `POST /api/resolve` to inspect event and obstacle selection without
connecting to the robot or playing audio.
