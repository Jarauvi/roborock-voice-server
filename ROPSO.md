# Ropso · Roborock S6 MaxV (a10, tanosv)

Start with the [Mistral handoff](HANDOFF.md) for current test status and remaining work.

**Confirmed on Ropso** — the robot played the Finnish `findme.wav` recording through
its own speaker using an encrypted voice message. The installed voice is still
English, sid 3, version 1. No background service has been installed.

## Speak Finnish

Run from the project directory. The first command plays a single message
while Ropso is charging. The second runs the event monitor in the foreground
until Ctrl+C. Use one monitor at a time.

```sh
.venv/bin/python ropso.py speak wav/findme.wav
.venv/bin/python prompts.py --play-robot
```

The monitor reads status every three seconds plus request time. It normally starts
silently. Finnish-only mode can announce ongoing positioning. The monitor respects the reported quiet-hours flag and selects clips for
cleaning, room, zone, spot, pause, resume, return, charging, go-to and
selected errors. It sends a new message when it detects a supported change.
It does not mute stock announcements. The computer and local server must
stay online. The monitor exits if the connection fails. Restart it after
reconnecting. Brief transitions can be missed. Charging and error reports
cannot always tell us why a cleaning job ended.

Omit `--play-robot` to print filenames only. Use `--samples 3` for a short
check or `--play-local` for ALSA playback on a computer with audio output.
A live test used an existing paused room job. Ropso reported paused → room
cleaning → paused (10 → 18 → 10). The same event selector and boosted
playback functions used by the monitor selected `resume_room.wav` (6.08 s)
and `pause.wav` (3.68 s). Both requests returned ok. The listener confirmed both Finnish lines played
in full with no audible English. Volume returned to
zero after each clip and to the original 100 on exit. The room job remained
paused. The reported cleaning timer stayed at zero during this short test.
A later interrupted run reached the dock and Ropso reported charging.
An uninterrupted full clean from the dock and back remains untested.

The first live attempt revealed that unsolicited status messages also arrive
on the RPC response channel. The client now checks for response data point 102,
matching request IDs and the expected status or volume response type.
The request counter starts at a randomized offset to reduce conflicts
between clients sharing the same response topic.

## Mute between Finnish messages

For a single test, run the first command. For automatic announcements with
the same volume behavior, run the second command and stop it with Ctrl+C.

```sh
.venv/bin/python ropso.py trial wav/findme.wav
.venv/bin/python prompts.py --finnish-only
```

The trial saves the current volume, verifies zero, invokes the built-in
sound test, waits four seconds, plays the Finnish clip at 100, verifies
zero again, then restores the saved setting after two seconds. The live
trial reported 100 → 0 → 100 → 0 → 100. Both playback requests returned ok.
The listener confirmed the complete Finnish clip and no audible stock voice.

The monitor saves the current volume and mutes Ropso until a supported event.
It prepares the message before raising the volume. It waits for the encoded
duration plus 350 ms after the playback reply, then mutes again. This is a
timer because the reply acknowledges the request without reporting when
the speaker finishes. Polling pauses during playback. A stock message can
still overlap the audible window. Other stock alerts, including errors without
Finnish mappings, can be silent while the monitor runs.

Normal exit and Ctrl+C restore the saved volume. Avoid changing volume from
another app during the session. A power loss, forced termination or persistent
connection failure may leave the last volume in place. Check it in the app
after an unexpected shutdown. No monitor starts automatically.

## Physical buttons and fault handling

With `--finnish-only`, the monitor remains active through a pause or fault.
It waits at least eight seconds after detecting cleaning, resume or return home, and
at least three seconds from the last sample with `is_locating` set. A
button test on Ropso showed positioning starting four seconds after
resume. The volume stayed at zero during that positioning interval in the first
delay test. The next revision added one Finnish positioning line after
four seconds of observed positioning. During the line the volume is 100.
After two reports of English positioning immediately after the home clip,
the same delay logic was extended to return mode. See the handoff for
which changes have been heard on the robot.
The pause clip waits three seconds so a built-in announcement can finish.
A changed state cancels a stale announcement. The monitor polls more
frequently while a clip is pending and timestamps volume checks.

An English error 3 was heard around the end of a resume clip. The sampled
state changed to paused with error 0. The exact volume at the instant
of the fault is unknown. The updated client also checks MQTT data point
120 for transient faults. If the robot has just stopped and reports an
error between polls, the corresponding Finnish error can replace a pause.
The monitor later observed two live error 3 notifications and the robot
accepted both Finnish error requests. A very brief fault that clears before
the next poll has only been simulated. Some hardware
warnings may be spoken without an MQTT notification. Stock alerts can
still interrupt messages while the volume is raised.

The optional `--resume-room-until-docked` command resumes a paused room job
and exits on verified charging, an error, or a manual pause. It does not
resume after a manual interruption. Use `--finnish-only` for ongoing button
tests without sending movement commands.

## Recordings and transport

All 96 masters in `wav/` have corresponding Finnish lines in `audio_fi.csv`.
The encoder now converts each WAV to 16 kHz mono Ogg Vorbis at quality 8. Both 8 kHz/q5 and 8 kHz/q8 were heard. The listener reported a little improvement at q8, then a much clearer sound at 16 kHz/q8.
It adjusts tempo for clips over ten seconds to fit the recorder's default
message duration. The original WAV masters remain 48 kHz mono. The 16 kHz/q8 conversion was confirmed on Ropso with findme.wav. Playback timing reads the sample rate from the Vorbis header.
The first clip confirmed audibly on Ropso was `findme.wav`.

The working request uses the device's fresh `get_random_pkey` response.
For compatibility with Roborock's V1 app, `play_audio` uses cipher suite 1.
The audio field is base64 of the RSA-wrapped IV and AES key followed by
AES-CBC encrypted Ogg bytes. This is the app's recorded-message protocol.
It is separate from the voice package installer. The last package error
reported in `get_sound_progress` does not describe message playback.

## Reproduce the checks

Run from the repository root with the existing Python 3.11 environment.
The network commands import local settings from the private, ignored
`voice_cmd.py`. Do not publish that file. The tested versions are
python-roborock 7.41.0, aiomqtt 2.5.1, pycryptodome 4.8.0 and imageio-ffmpeg 0.8.2.

```sh
python3 check_voice.py
.venv/bin/python -m unittest -v test_ropso
.venv/bin/python ropso.py encode wav/findme.wav /tmp/ropso-findme.ogg
.venv/bin/python ropso.py status
```

The first command requires ccrypt. It checks legacy archive filenames and PCM
frames. The unit tests mock the installation and never send commands to Ropso.
Only the status command in this block connects to the robot.

## Native package experiments

The three Finnish .pkg files use the legacy Dustcloud format. No Finnish package has installed successfully.

### English control

`.venv/bin/python ropso.py english` **changes the active voice** and can play
a sound. The original slot is English sid 1, version 3. The [Xiaomi catalog](https://awsde0.fds.api.xiaomi.com/tanosv/app/voice-pkg/info)
assigns English sid 3 to [tanosv_en_v6.pkg](https://awsde0.fds.api.xiaomi.com/tanosv/app/voice-pkg/package/tanosv_en_v6.pkg).
Restoring slot 1 has not been tested.

The catalog repeats one digest for several languages. Xiaomi's HTTP Content-MD5
and ETag agree with both downloaded copies at `04b50630731a1a05c05bd5a65604b3b2`
(1,810,916 bytes). The script checks a pinned SHA-256 and the response checksum
before sending the vendor URL and MD5. The robot downloads separately, so a
network failure here may reflect the robot's internet access. This test does
not exercise a local file server. Require a fresh state 3 and active sid 3.
A previous state 4, error 3 at 100% cannot by itself distinguish a bad transfer
from package rejection. No verified signing procedure is available.

## Results on Ropso, 18 December 2026

| Package | Source | Requested sid | Result |
| --- | --- | --- | --- |
| Xiaomi English | Xiaomi HTTPS | 3 | State 3, error 0. Active slot changed from 1 to 3 |
| Xiaomi English | Temporary LAN server | 3 | Full GET. First trial retained success, second trial changed from failure to state 3, error 0 |
| Finnish 16 kHz | Same LAN server code | 999 | 100%, state 4, error 3 |
| Finnish 16 kHz | Same LAN server code | 3 | 100%, state 4, error 3 |

The last read confirmed English sid 3, version 1. The error belongs to the last
Finnish attempt. The LAN server sent the complete files and used the MD5 of
the exact bytes served. There is no device-side hash available for comparison.
The custom sid alone cannot explain the failure. File size, packaging and
signature validation remain possible factors. A [community report about this
model](https://4pda.to/forum/index.php?showtopic=1055907&st=1300) describes
manufacturer signing. The test does not identify which check failed.

`.venv/bin/python compare_packs.py` performs **two live installation attempts**
using sid 3 and a temporary HTTP server restricted to Ropso's reported IP.
It requires the original Finnish file and English sid 3 active. It stops if the
English control cannot be verified. A very fast reinstall may show only the
previous success state. In that case the script times out conservatively.
The server stops when the trial ends. No further retries are scheduled.
