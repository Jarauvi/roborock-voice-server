# Voice-set JSON reference

A voice set contains `settings.json`, `events.json`, `rooms.json`, and
optionally `clips/` with WAV files. Edit the JSON directly to change event
messages and AI prompts. The setup menu configures providers; it does not edit
prompts.

## File responsibilities

| File | Purpose |
|---|---|
| `settings.json` | Shared speech and AI providers, system prompt, and generic AI fallback prompt. |
| `events.json` | Event messages and prompts, optional trigger settings, obstacle-type variants, and idle monologue settings. |
| `rooms.json` | Room names and room-specific event messages and prompts. |
| `clips/*.wav` | Audio variants referenced by `audio` lists. |

Each event output keeps its `audio`, `tts`, and `ai` choices together. Room
event overrides use the same fields. The resolver tries AI, then prewritten
TTS, then audio, skipping choices whose provider is unavailable. It tries the
next choice if rendering fails. Each list is randomized when selected.

## `settings.json`

The root object contains exactly `speech` and `text_generation`.

```json
{
  "speech": {
    "engine": "piper-local",
    "voice": "en_US-lessac-medium.onnx"
  },
  "text_generation": {
    "engine": "none",
    "system": "You are a lively robot vacuum narrator. Speak in English, use first person, and add a playful dry turn while staying accurate.",
    "prompt_template": "The robot has event '{event}'. Give a brief useful update. Context: {context}",
    "max_tokens": 120
  }
}
```

### `speech`

This configures the renderer used by both `tts` and `ai` output.

**Local Piper:**

```json
{"engine":"piper-local","voice":"en_US-lessac-medium.onnx"}
```

`voice` can be a model filename in the installed Piper directory or a model
path. Optional `synthesis` holds Piper synthesis options.

**OpenAI-compatible speech endpoint:**

```json
{
  "engine": "openai-compatible",
  "base_url": "https://api.example/v1",
  "model": "voice-model",
  "voice": "alloy",
  "response_format": "wav",
  "speed": 1.0,
  "key_env": "TTS_API_KEY",
  "instructions": "Speak clearly and warmly."
}
```

Use `base_url` (the adapter appends `/audio/speech`) or a complete `url`.
The endpoint must return WAV audio. `instructions` and `speed` are optional
OpenAI Speech API fields; compatible providers may not support them. OpenAI's
existing Speech API models are scheduled to shut down on 2027-01-06.

**Mistral Voxtral speech endpoint:**

```json
{
  "engine": "mistral",
  "base_url": "https://api.mistral.ai/v1",
  "model": "voxtral-mini-tts-3-0",
  "voice_id": "voice_478",
  "response_format": "wav",
  "key_env": "MISTRAL_API_KEY"
}
```

The Mistral adapter uses `voice_id` and decodes the base64 `audio_data`
response to WAV. Its current speech endpoint does not support a separate
`instructions` field. Voxtral-specific options are `expressiveness` (1–4),
`phoneme_hints` (word-to-phoneme-list object), and `watermarking` (boolean).

**ElevenLabs:**

```json
{
  "engine": "elevenlabs",
  "base_url": "https://api.elevenlabs.io/v1",
  "key_env": "ELEVENLABS_API_KEY",
  "voice_id": "your_voice_id",
  "model": "eleven_multilingual_v2",
  "output_format": "wav_24000",
  "voice_settings": {
    "stability": 0.5,
    "similarity_boost": 0.75,
    "style": 0.0,
    "use_speaker_boost": true,
    "speed": 1.0
  }
}
```

`voice_settings` accepts `stability`, `similarity_boost`, and `style` from 0 to
1, `speed` from 0.7 to 1.2, and boolean `use_speaker_boost`. Speed is ignored
by some ElevenLabs models; consult the selected model's documentation.

**Azure Speech:**

```json
{
  "engine": "azure-speech",
  "region": "eastus2",
  "key_env": "AZURE_SPEECH_KEY",
  "voice": "en-US-AriaNeural",
  "locale": "en-US",
  "style": "cheerful",
  "style_degree": 1.0,
  "role": "YoungAdultFemale",
  "rate": "+5%",
  "pitch": "+0%",
  "volume": "+0dB",
  "output_format": "riff-24khz-16bit-mono-pcm"
}
```

Azure options are rendered through SSML. `style`, `style_degree`, and `role`
depend on voice support. The adapter returns RIFF/WAV PCM. Both native adapters
accept `key` or `key_env` for credentials. The legacy `online` adapter remains
available for custom services; `none` disables TTS.

### `text_generation`

AI text generation is disabled by default. To enable an OpenAI-compatible chat
completions endpoint:

```json
{
  "engine": "openai-compatible",
  "url": "https://api.example/v1/chat/completions",
  "model": "chat-model",
  "key_env": "CHAT_API_KEY",
  "system": "You are a lively, concise robot narrator. Keep event details accurate.",
  "prompt_template": "The robot has event '{event}'. Give a short update. Context: {context}",
  "max_tokens": 120,
  "reasoning_effort": "none",
  "temperature": 0.7
}
```

| Key | Meaning |
|---|---|
| `engine` | `none` or `openai-compatible`. |
| `url` | Complete chat-completions endpoint. Alternatively use `base_url`; `/chat/completions` is appended. |
| `model` | Required provider model name. |
| `key` / `key_env` | API key value or environment-variable name. `key_env` wins if both are set. Keep keys private. |
| `system` | Shared system prompt used by event AI prompts. |
| `prompt_template` | Generic prompt for events with no configured outputs. |
| `max_tokens` | Maximum response tokens; defaults to 100. |
| `reasoning_effort` | Optional provider parameter, such as `none`. Use only when supported by the provider and model. |
| `temperature` | Optional sampling temperature. |

The system and generic prompts are ordinary JSON strings, so users can read
and edit them here. Event-specific AI instructions belong in the event's
`ai` list.

## `events.json`

The root contains one `events` object. Each event value uses this shape:

```json
{
  "events": {
    "charging_complete": {
      "audio": ["cc1.wav", "cc2.wav"],
      "tts": ["It seems my charging is complete.", "That was a good nap. Charging complete!"],
      "ai": ["Announce that charging is complete with a short, dry joke."],
      "enabled": true
    }
  }
}
```

| Key | Type | Meaning |
|---|---|---|
| `audio` | array of filenames | Random WAV choices in this set's `clips/` directory. Missing files and paths are ignored. |
| `tts` | array of strings | Random prewritten lines. Requires a configured speech renderer. |
| `ai` | array of strings | Random event instructions sent to the configured AI provider, then rendered by the speech provider. |
| `enabled` | boolean | `false` suppresses this event; optional triggers and obstacle announcements require `true`. Missing obstacle `enabled` is treated as `false`. |
| `thresholds` | array or object | Trigger-specific thresholds, used by battery and cleaning-milestone events. |
| `minimum_confidence` | number 0–100 | Obstacle announcement confidence filter. |
| `default`, `by_type` | objects | Default and typed output entries for `obstacle_detected`. |
| `minimum_interval_minutes`, `maximum_interval_minutes`, `max_per_job` | integers | Idle monologue schedule and per-cleaning-job limit. |
| `remember_events`, `memory_days` | boolean, integer | Store recent monitor events for AI idle comments; memory is off by default and limited to 1–30 days. |
| `proximity_radius` | non-negative integer | Match stored events within this raw map-coordinate radius on the same map; `0` disables location matching. |

No `strategy` field is needed. The fixed fallback order is AI, then TTS, then
audio. For example, a prewritten TTS line falls back to audio if the speech
provider is disabled or fails. AI prompt strings can use `{event}`, `{context}`,
and fields available in the event context, such as `{room_name}`,
`{confidence}`, or `{error_code}`. The service appends event and context
information if the prompt does not include `{context}`.

An event without an `ai` list does not automatically override its TTS or audio
with AI. The generic `settings.json` prompt is used when AI is configured for
an event with no other output choices.

### Obstacle types

Obstacle detections use one structured `obstacle_detected` event. Support is
built in, but announcements are disabled by default; set `enabled` to `true`
to opt in. The resolver tries the numeric type key (such as `type_3`), then its
recognized object-name slug (such as `cable`), then `default`. If a typed
variant has no usable output, it falls through to the next entry.

```json
{
  "events": {
    "obstacle_detected": {
      "enabled": true,
      "minimum_confidence": 50,
      "default": {
        "audio": [],
        "tts": ["I spotted an obstacle. The floor is full of surprises."],
        "ai": ["Name only the detected object, then add a dry quip. Do not claim you avoided it. Context: {context}"]
      },
      "by_type": {
        "type_3": {"audio": [], "tts": [], "ai": ["Describe only the obstacle in context, with a playful quip. Context: {context}"]},
        "cable": {"audio": [], "tts": ["A cable! Untangling myself is not in my contract."], "ai": ["Name the cable as the detected obstacle and add a dry quip. Do not claim you avoided it. Context: {context}"]}
      }
    }
  }
}
```

A threshold of `0` accepts detections with missing confidence.

### Optional status triggers

Optional triggers are off by default. Enable a supported trigger with
`"enabled": true` and configure one or more output fields:

```json
{
  "events": {
    "battery_low": {"enabled": true, "thresholds": [20, 10], "audio": [], "tts": ["Battery low. I prefer a little more drama in my warnings."], "ai": ["Say the battery crossed the configured low threshold. Mention its percentage if provided, keep the charging need clear, and add a small joke. Context: {context}"]},
    "docked": {"enabled": true, "audio": [], "tts": ["Back at base. Parking remains my strongest skill."], "ai": ["Say you have arrived at the dock. Do not claim the battery is full. Add a dry parking joke. Context: {context}"]},
    "charging_complete": {"enabled": true, "audio": [], "tts": ["Fully charged. I expect a parade."], "ai": ["Announce that charging is complete and you are ready for duty. Do not claim cleaning has started. Add a brief quip. Context: {context}"]},
    "cleaning_milestone": {"enabled": true, "thresholds": {"area_m2": [20], "minutes": [30]}, "audio": [], "tts": [], "ai": ["Report the provided progress accurately, with a modest quip. Context: {context}"]},
    "cleaning_power_changed": {"enabled": true, "audio": [], "tts": [], "ai": ["Announce the reported power change without guessing why. Context: {context}"]},
    "maintenance_status": {"enabled": true, "thresholds": {"main_brush": [25, 10, 0], "side_brush": [25, 10, 0], "filter": [25, 10, 0], "sensors": [25, 10, 0]}, "audio": [], "tts": ["My {component_name} is at {remaining_percent}% life."], "ai": ["Announce the {component_name} at {remaining_percent}% remaining. Context: {context}"]}
  }
}
```

- `battery_low.thresholds` is a list of battery percentages. It fires on a
  downward crossing and rearms after the battery rises five points above a
  threshold.
- `docked` announces entry into the charging state. Use it instead of
  `charging` if you want to avoid both announcements for the same transition.
- `charging_complete` announces entry into the fully charged state.
- `cleaning_milestone.thresholds.area_m2` and `.minutes` fire once per job.
- `cleaning_power_changed` reports changes in the robot's fan-power setting.
- `maintenance_status.thresholds` configures percentage thresholds independently
  for `main_brush`, `side_brush`, `filter`, and `sensors`. It polls the robot's
  consumable status every five minutes while enabled, announces each downward
  threshold once, and rearms it after the reported life rises above that
  threshold. The default set provides 25%, 10%,
  and 0% thresholds but leaves this event disabled. Devices that do not return
  consumable data are skipped without affecting other monitor events. For
  component-specific recordings, name catalog clips
  `maintenance_status_<component>_<threshold>pct.wav` (for example,
  `maintenance_status_filter_10pct.wav`). `sync_csv.py` registers these as
  threshold-specific outputs; they inherit the event's AI prompt and provide
  matching static TTS/audio fallback choices.
- `obstacle_detected.enabled` opts into map-derived object announcements. It is
  `false` in the default set; set it to `true` to announce detections.
- `obstacle_detected.minimum_confidence` filters map detections when enabled.
  A value of `0` includes detections with missing confidence.
- `obstacle_detected.duplicate_radius` suppresses repeated detections of the
  same object type within this map-coordinate radius. It defaults to `500`;
  use `0` for exact-coordinate deduplication only.

These are status-derived triggers. Setting `enabled` on an arbitrary event
does not make the monitor detect it. `idle_monologue` is a separate timed
monitor feature, also disabled by default:

```json
{
  "events": {
    "idle_monologue": {
      "enabled": false,
      "minimum_interval_minutes": 8,
      "maximum_interval_minutes": 15,
      "max_per_job": 2,
      "remember_events": false,
      "memory_days": 7,
      "proximity_radius": 1000,
      "audio": [],
      "tts": ["Just me, the floor, and an unreasonable amount of dust."],
      "ai": ["Use recent_memories for a nearby callback to a prior robot event when useful. Treat them as the only evidence."]
    }
  }
}
```

When enabled, the server chooses a random interval between the configured
minimum and maximum, then announces at most `max_per_job` times during one
cleaning job. Set the limit to `0` to silence them without disabling the
configuration. The scheduler waits for active cleaning, avoids quiet hours,
and lets ordinary status and queued optional events go first. It does not
repeat an idle audio clip during the same cleaning job. Its output uses
the normal AI → TTS → audio fallback order. `remember_events: true` stores
notable monitor events, including errors, room transitions, and map-reported
objects, locally in `ROBOROCK_VOICE_DATA_DIR/event-memory.json`. Entries record
event, timestamp, and coordinates and room when available; `memory_days`
controls retention and prunes older entries. It stores no photos or photo IDs.
When current map coordinates are available, only events within
`proximity_radius` of the robot on the same map are supplied for AI context.
That makes each remembered event's coordinates the center of a small recall
area. If no memory is nearby, AI is told that none are nearby. When the current
position is unavailable, or `proximity_radius` is `0`, the server supplies
recent events without location filtering. The `recent_memories` context field
gives AI a short factual summary.

## `rooms.json`

The root contains one `rooms` object. Room IDs are strings matching the IDs in
the Roborock map. Room event entries use the same `audio`, `tts`, `ai`, and
`enabled` fields as `events.json`.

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
          "tts": ["The kitchen appears clean. The dust has been formally evicted."],
          "ai": ["Say {room_name} appears clean, not definitively complete. Add a dry quip. Context: {context}"]
        },
        "idle_monologue": {
          "audio": [],
          "tts": ["The kitchen is unusually quiet. I distrust it."],
          "ai": ["Offer a short idle thought inspired by {room_name}. Mention it naturally and invent no room details. Context: {context}"]
        }
      }
    }
  }
}
```

If a room event has no usable output, the resolver uses the matching global
event. `room_id` and `room_name` are included in context; an absent name
falls back to `room <id>`.

Idle monologues receive the latest map location in context, including
`room_id`, `room_name`, `map_id`, and coordinates when available. Defining an
`idle_monologue` entry under a room lets that room use its own lines or prompt;
otherwise the global idle monologue definition is used.

`room_cleaned` is inferred when selected-room cleaning moves from one
detected room to another. It describes the previous room as apparently
finished, not definitively complete.

## Validation and safe editing

- Keep `settings.json`'s root keys exactly `speech` and `text_generation`;
  keep `rooms.json`'s root key exactly `rooms`.
- `events.json` must have an `events` object.
- Use valid JSON and keep room IDs as strings.
- Keep secrets out of committed examples. Prefer `key_env` for provider keys.
- Use `POST /api/resolve` to inspect the selected output and fallback list
  without playing audio or issuing a robot command.
