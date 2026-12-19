# Voice-set JSON reference

A voice set is a directory containing `settings.json`, `events.json`,
`rooms.json`, and optionally `clips/` with WAV files. The setup procedure
creates these files. You can edit them while the service is stopped or use the
configuration API. JSON is case-sensitive; use double quotes and do not add
comments or trailing commas.

## File roles and precedence

| File | Purpose |
|---|---|
| `settings.json` | Required shared speech renderer and AI text-provider configuration. |
| `events.json` | Output strategies for event keys, optional-event triggers, and obstacle-type variants. |
| `rooms.json` | Map room IDs to readable names and add room-specific event outputs. |
| `clips/*.wav` | Audio files referenced by `audio` lists. These are not defined in JSON. |

An event or room can override the shared speech renderer with `tts` and the
shared AI provider or prompts with `ai`. A room's event output is tried first;
if it resolves to no playable output, the corresponding global event entry is
used. Missing event prompt overrides use the built-in semantic prompt for
recognized events. See [AI prompt selection](#ai-prompt-configuration).

## `settings.json`

The root object must contain exactly two objects: `speech` and
`text_generation`.

```json
{
  "speech": {
    "engine": "piper-local",
    "voice": "en_US-lessac-medium.onnx"
  },
  "text_generation": {
    "engine": "none"
  }
}
```

### `speech`

This selects how text is converted to WAV audio. Text generation and speech
rendering are separate steps: `prewritten_tts` uses text from `texts`, while
`ai_tts` first generates text and then uses the same speech renderer.

**Local Piper** (the usual default):

```json
{"engine":"piper-local","voice":"en_US-lessac-medium.onnx"}
```

`voice` can be a model filename in the installed Piper directory or a model
path. Optional `synthesis` is an object of Piper `SynthesisConfig` options.

**OpenAI-compatible speech endpoint:**

```json
{
  "engine": "openai-compatible",
  "base_url": "https://api.example/v1",
  "model": "voice-model",
  "voice": "alloy",
  "response_format": "wav",
  "key_env": "TTS_API_KEY",
  "instructions": "Speak clearly and warmly.",
  "speed": 1.0,
  "timeout": 45
}
```

Use either `base_url` (the adapter appends `/audio/speech`) or a complete
`url`. `model` is required. `voice`, `instructions`, `speed`, and `timeout` are
optional. The endpoint must return WAV; `response_format` is currently fixed
to `wav`. Supply credentials as `key` or preferably `key_env` naming an
environment variable. If both are present, `key_env` takes precedence.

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

The Mistral adapter sends `POST {base_url}/audio/speech`, uses `voice_id`,
and decodes the base64 `audio_data` field into WAV bytes. `url` can specify a
complete endpoint instead. `model`, `voice_id`, and WAV output are required.
Mistral's endpoint does not currently support the `instructions` field; use
inline emotion and pace tags in the text when appropriate.

**Custom online adapter:** `{"engine":"online","url":"https://…","voice":"…","key":"…"}`
posts `{"text":…, "voice":…}` and sends a Bearer authorization header. This
is a small legacy adapter; for new providers, prefer `openai-compatible`.

Set `engine` to `none` to disable text-to-speech. Supported engine names are
`piper-local`, `openai-compatible`, `mistral`, `online`, and `none`.

### `text_generation`

This configures the optional AI step used by `ai_tts`. Disabled by default:
`{"engine":"none"}`. For any OpenAI-compatible chat-completions provider:

```json
{
  "engine": "openai-compatible",
  "url": "https://api.example/v1/chat/completions",
  "model": "chat-model",
  "key_env": "CHAT_API_KEY",
  "system": "You are a concise, factual robot narrator.",
  "prompt_template": "Use the supplied event guidance. Context: {context}",
  "max_tokens": 100,
  "reasoning_effort": "none",
  "temperature": 0.7
}
```

| Key | Meaning |
|---|---|
| `engine` | `none` or `openai-compatible`. |
| `url` | Complete chat-completions endpoint. Alternatively use `base_url`; `/chat/completions` is appended. |
| `model` | Required provider model name. |
| `key` / `key_env` | API key value or environment variable name. `key_env` wins if both are set. Keys in settings are stored locally; avoid committing secrets. |
| `system` | Shared system prompt. Built-in default is used if omitted. |
| `prompt_template` | Shared fallback user prompt for event names without a built-in prompt. |
| `max_tokens` | Maximum generated response tokens; defaults to `100`. |
| `reasoning_effort` | Optional effort sent to compatible providers, such as `none`. Support and values depend on the provider and model. |
| `temperature` | Optional provider sampling temperature. Omit to use provider default. |

`url` takes precedence over `base_url`. `engine: none` needs no other fields.

## `events.json`

The root has one `events` object. Each key is an event name such as `start`,
`error3`, `room_entered`, or `battery_low`; each value is an output entry.

### Output entry fields

```json
{
  "strategy": ["audio", "prewritten_tts", "ai_tts"],
  "audio": ["start.wav", "start_alt.wav"],
  "texts": ["Cleaning started.", "The dust patrol is underway."],
  "tts": {"engine": "piper-local", "voice": "en_US-lessac-medium.onnx"},
  "ai": {"system": "Be brief.", "prompt_template": "Announce {event}. Context: {context}"}
}
```

| Key | Type | Meaning |
|---|---|---|
| `strategy` | string or array of strings | Ordered choices: `audio`, `prewritten_tts`, `ai_tts`. First usable choice wins. Defaults to all three in that order. |
| `audio` | array of filenames | WAV choices, selected randomly. Files must exist directly in this set's `clips/` directory. Missing files and paths are ignored. |
| `texts` | array of strings | Prewritten lines, selected randomly. Used by `prewritten_tts`; requires a working `speech` renderer. |
| `tts` | object | Complete speech-renderer config for this entry; replaces shared `settings.json.speech`. |
| `ai` | object | AI provider and/or prompt overrides. Fields omitted here inherit from shared `text_generation`, then event prompts are applied as described below. |
| `enabled` | boolean | Enables a supported optional monitor trigger only when exactly `true`. It does not enable arbitrary native event monitoring. |
| `thresholds` | array or object | Trigger-specific thresholds; currently used by `battery_low` and `cleaning_milestone`. |
| `minimum_confidence` | number 0–100 | Obstacle announcement confidence filter, on the special `obstacle_detected` entry. |
| `default`, `by_type` | objects | Fallback and typed outputs on the special `obstacle_detected` entry. |

A WAV or text list can be empty. If no strategy can run, the event is skipped.
For text strategies, both the corresponding text source and a speech renderer
must be available; `ai_tts` additionally requires an enabled AI text provider.
Entries can contain extra optional-trigger metadata, but ordinary event output
uses only the output fields above.

### Strategy examples

Audio, randomized when there is more than one file:

```json
{"strategy":["audio"],"audio":["pause.wav","pause_alt.wav"],"texts":[]}
```

Randomized prewritten TTS, with AI as a fallback:

```json
{"strategy":["prewritten_tts","ai_tts"],"audio":[],"texts":["Taking a quick break.","Paused. The dust can wait."]}
```

AI-generated wording and configured TTS:

```json
{"strategy":["ai_tts"],"audio":[],"texts":[]}
```

### Obstacle event

Obstacle detections use one structured entry rather than separate top-level
events for every object. The resolver tries the detected numeric type key
(`type_3`), then its recognized object-name slug (such as `cable`), then
`default`. If a typed variant has no playable strategy, it falls through.

```json
{
  "events": {
    "obstacle_detected": {
      "minimum_confidence": 50,
      "default": {"strategy":["ai_tts"],"audio":[],"texts":[]},
      "by_type": {
        "type_3": {"strategy":["prewritten_tts"],"audio":[],"texts":["Obstacle ahead."]},
        "cable": {"strategy":["prewritten_tts"],"audio":[],"texts":["A cable is in my way."]}
      }
    }
  }
}
```

The threshold filters detections below the configured confidence. A threshold of
`0` accepts detections with missing confidence too. Each nested `default` or
`by_type` value uses the ordinary output-entry fields, including `tts` and `ai`.

### Optional status triggers

These events are disabled unless their entry has `"enabled": true`. A trigger
also needs an output strategy configured on the same entry.

```json
{
  "events": {
    "battery_low": {"enabled":true,"thresholds":[20,10],"strategy":["prewritten_tts"],"audio":[],"texts":["Battery is low."]},
    "docked": {"enabled":true,"strategy":["prewritten_tts"],"audio":[],"texts":["I'm home."]},
    "charging_complete": {"enabled":true,"strategy":["prewritten_tts"],"audio":[],"texts":["Fully charged."]},
    "cleaning_milestone": {"enabled":true,"thresholds":{"area_m2":[20],"minutes":[30]},"strategy":["ai_tts"],"audio":[],"texts":[]},
    "cleaning_power_changed": {"enabled":true,"strategy":["ai_tts"],"audio":[],"texts":[]}
  }
}
```

- `battery_low.thresholds` is a list of battery percentages. It fires on a
  downward crossing and rearms after the battery rises five points above a
  threshold.
- `docked` announces entry into the charging state. Use it instead of `charging`
  if you want to avoid both announcements for the same transition.
- `charging_complete` announces entry into the fully charged state.
- `cleaning_milestone.thresholds.area_m2` and `.minutes` are lists of progress
  thresholds. Each threshold fires once per cleaning job.
- `cleaning_power_changed` reports changes in the robot's fan-power setting;
  the value can change automatically, so enable only if useful.

These are status-derived triggers, separate from ordinary events inferred by
the monitor (cleaning mode transitions, pause, navigation, charging, errors,
and map changes). Setting `enabled` on an arbitrary event does not make the
monitor detect it.

### Event names

The API can resolve any configured key. The monitor only emits events it can
infer from robot status, map data, and supported triggers. The example set also
contains native voice-message keys from `audio.csv`; those are usable through
the API when configured but are not necessarily inferred by the monitor.

Built-in AI prompt guidance is provided for `start`, `resume_clean`, `spot`,
`resume_spot`, `zone`, `resume_zone`, `room`, `resume_room`, `pause`, `home`,
`charging`, `docked`, `charging_complete`, `clean_finish`, `room_complete`,
`zone_complete`, `room_entered`, `room_cleaned`, `obstacle_detected`, `bin_out`,
`bin_in`, `error_internal`, `battery_low`, `cleaning_milestone`,
`cleaning_power_changed`, `goto`, `goto_complete`, `goto_failed`, `remote`, and
`remote_complete`. Numeric `errorN` events receive generic error-code guidance.
Unlisted event keys use the shared fallback prompt.

## `rooms.json`

The root contains only a `rooms` object. Keys are room IDs as strings, matching
IDs from the Roborock map. Each value may contain a display `name` and an
`events` object of room-specific output entries:

```json
{
  "rooms": {
    "22125": {
      "name": "Kitchen",
      "events": {
        "room_entered": {
          "strategy": ["audio", "prewritten_tts"],
          "audio": ["kitchen_entered.wav"],
          "texts": ["Entering the kitchen. The crumbs know I'm here."]
        },
        "room_cleaned": {
          "strategy": ["ai_tts", "prewritten_tts"],
          "audio": [],
          "texts": ["The kitchen appears clean."],
          "ai": {
            "prompt_template": "The robot just left {room_name}. Say the room appears clean, not definitively complete. Context: {context}"
          }
        }
      }
    }
  }
}
```

Room event values use the same output-entry fields as `events.json`. Omit a room
event to inherit its global event configuration. `room_id` and `room_name` are
included in the event context; an absent name falls back to `room <id>`. A room
output that resolves to no usable strategy also falls back to the global event.

`room_cleaned` is inferred when selected-room cleaning moves from one detected
room to another. It describes the previous room as apparently finished; the map
does not provide a definitive room-completion signal, and the final room may
have no subsequent transition.

## AI prompt configuration

The shared system prompt is `settings.json.text_generation.system`. Built-in
event guidance is selected automatically and is not copied into every entry in
`events.json`. An entry's `ai.prompt_template` explicitly replaces that event's
built-in guidance. An entry's `ai.system` replaces the shared system prompt for
that entry. Any other AI provider fields in `ai` override the shared provider
configuration. To return to built-in guidance, remove `ai.prompt_template`;
remove `ai.system` to inherit the shared system prompt.

Prompt templates accept `{event}`, `{context}`, and fields present in that
event's context, for example `{room_name}`, `{confidence}`, or `{error_code}`.
`{context}` is serialized as JSON. Only use fields supplied for that event;
unknown placeholders cannot be filled. `errorN` events provide `error_code`.

A sensible custom event override keeps the event meaning precise and lets the
AI choose the wording:

```json
{
  "ai": {
    "prompt_template": "The robot detected {description}. Mention the confidence ({confidence}%). Do not guess what the object is beyond the supplied description. Context: {context}"
  }
}
```

## Validation and safe editing

- Keep `settings.json`'s root keys exactly `speech` and `text_generation`;
  keep `rooms.json`'s root key exactly `rooms`.
- `events.json` must have an `events` object.
- Use valid JSON and keep event/room IDs as strings where shown.
- Keep secrets out of committed examples. Prefer environment variables via
  `key_env` for provider credentials.
- Use `POST /api/resolve` to check which event/room/obstacle strategy is chosen
  without playing audio or issuing a robot command.
- Run the server setup menu to configure providers and prompts interactively;
  this reference documents the resulting JSON for manual edits.
