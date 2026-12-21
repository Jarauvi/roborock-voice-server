import argparse
from contextlib import asynccontextmanager
import io
import tempfile
import wave
from pathlib import Path
import unittest
from unittest.mock import patch, AsyncMock

import roborock_voice_server


def make_wav(sample_rate=8000, frames=800):
    """Create a tiny silent WAV fixture without checked-in or personal audio."""
    handle = tempfile.NamedTemporaryFile(suffix=".wav", delete=False)
    handle.close()
    with wave.open(handle.name, "wb") as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(sample_rate)
        output.writeframes(b"\0\0" * frames)
    return Path(handle.name)


def make_ogg(seconds=1, sample_rate=8000):
    audio = bytearray(96)
    audio[0:4] = b"OggS"
    audio[20:27] = b"\x01vorbis"
    audio[32:36] = sample_rate.to_bytes(4, "little")
    audio[60:64] = b"OggS"
    audio[66:74] = (seconds * sample_rate).to_bytes(8, "little")
    return bytes(audio)


class ControlTest(unittest.IsolatedAsyncioTestCase):
    async def control(self, *replies):
        self.rpc = AsyncMock(side_effect=replies)

        @asynccontextmanager
        async def connect(*, on_error=None):
            yield self.rpc, None

        with (patch.object(roborock_voice_server, "connect", connect),
              patch.object(roborock_voice_server, "stock_params", return_value={"sid": 3}),
              patch.object(roborock_voice_server.asyncio, "sleep", AsyncMock()),
              patch("sys.stdout", io.StringIO())):
            await roborock_voice_server.run(argparse.Namespace(command="english"))

    english = {"language": "en", "sid_in_use": 1}
    ready = {"state": 8, "dnd_enabled": 0, "error_code": 0}
    failed = {"state": 4, "error": 3}
    installed = {"state": 3, "error": 0}

    async def test_control(self):
        await self.control(self.english, self.failed, self.ready, "ok",
                           {"state": 1}, self.installed, {"sid_in_use": 3, "language": "en"})
        self.rpc.assert_any_await("dnld_install_sound", {"sid": 3})

    async def test_dnd(self):
        with self.assertRaises(ValueError):
            await self.control(self.english, self.failed, dict(self.ready, dnd_enabled=1))
        self.assertEqual(self.rpc.await_count, 3)

    async def test_stale_success(self):
        with self.assertRaises(SystemExit):
            await self.control(self.english, self.installed, self.ready, "ok",
                               *([self.installed] * 60), self.english)

    async def test_error(self):
        with self.assertRaises(SystemExit):
            await self.control(self.english, self.failed, self.ready, "ok",
                               {"state": 1}, self.failed, self.english)

    def test_bad_download(self):
        with patch("urllib.request.urlopen", return_value=io.BytesIO(b"wrong package")):
            with self.assertRaises(ValueError):
                roborock_voice_server.stock_params()

    def test_vorbis(self):
        path = make_wav()
        self.addCleanup(path.unlink, missing_ok=True)
        audio = roborock_voice_server.encode_clip(path)
        self.assertTrue(audio.startswith(b"OggS"))
        header = audio.index(b"\x01vorbis")
        self.assertEqual(audio[header + 11], 1)
        self.assertEqual(int.from_bytes(audio[header+12:header+16], "little"), 16000)


class PromptTest(unittest.TestCase):
    def events(self, *samples):
        from prompts import prompt

        previous = None
        result = []
        for state, error, quiet in samples:
            current = dict(state=state, error_code=error, dnd_enabled=quiet)
            name = prompt(previous, current)
            previous = current
            if name:
                result.append(name)
        return result

    def test_round_trip(self):
        self.assertEqual(self.events(*[(s, 0, 0) for s in (8, 5, 5, 10, 5, 6, 15, 8, 8)]),
                         ["start", "pause", "resume_clean", "home", "charging"])

    def test_state_change_during_quiet_hours(self):
        self.assertEqual(self.events((8, 0, 0), (5, 0, 1), (5, 0, 0)), [])

    def test_error_once(self):
        self.assertEqual(self.events((5, 0, 0), (12, 8, 0), (12, 8, 0), (12, 25, 0)), ["error8"])

    def test_cleaning_modes(self):
        self.assertEqual(self.events(*[(s, 0, 0) for s in (8, 17, 10, 17, 3, 18, 3, 11)]),
                         ["zone", "pause", "resume_zone", "room", "spot"])

    def test_fault_bin_navigation_remote_and_completion_transitions(self):
        from prompts import prompt
        from roborock.data.v1.v1_code_mappings import RoborockStateCode as State
        state = lambda value, error=0, mode=3: {
            "state": value, "error_code": error, "dnd_enabled": 0, "in_cleaning": mode}
        self.assertIsNone(prompt(None, state(5)))
        self.assertIsNone(prompt(state(5), {**state(10), "dnd_enabled": 1}))
        self.assertEqual(prompt(state(10), state(10, 9)), "bin_out")
        self.assertEqual(prompt(state(10, 9), state(10)), "bin_in")
        self.assertEqual(prompt(state(10), state(10, 32)), "error_internal")
        self.assertIsNone(prompt(state(10), state(10, 20)))
        self.assertEqual(prompt(state(State.cleaning), state(State.returning_home)), "home")
        self.assertEqual(prompt(state(State.returning_home), state(State.charging)), "charging")
        self.assertIsNone(prompt(state(State.charging_complete), state(State.charging)))
        self.assertEqual(prompt(state(State.cleaning), state(State.going_to_target)), "goto")
        self.assertIsNone(prompt(state(State.going_to_target), state(State.paused)))
        self.assertEqual(prompt(state(State.going_to_target), state(State.idle)), "goto_complete")
        self.assertEqual(prompt(state(State.cleaning), state(State.remote_control_active)), "remote")
        self.assertEqual(prompt(state(State.remote_control_active), state(State.paused)),
                         "remote_complete")
        self.assertEqual(prompt(state(State.segment_cleaning), state(State.returning_home, mode=0)),
                         "room_complete")
        self.assertEqual(prompt(state(State.zoned_cleaning), state(State.returning_home, mode=0)),
                         "zone_complete")
        self.assertEqual(prompt(state(State.cleaning), state(State.returning_home, mode=0)),
                         "clean_finish")


class VoiceMessageTest(unittest.TestCase):
    def test_playback_format(self):
        import base64
        from Crypto.Util.Padding import unpad

        recipient = roborock_voice_server.RSA.generate(1024)
        public = {"e": format(recipient.e, "x"), "n": format(recipient.n, "x")}
        path = make_wav()
        self.addCleanup(path.unlink, missing_ok=True)
        audio = roborock_voice_server.encode_clip(path)
        params = roborock_voice_server.playback_params(audio, public)
        self.assertEqual(params["security"], {"cipher_suite": 1})
        wire = base64.b64decode(params["audio"], validate=True)
        size = recipient.size_in_bytes()
        header = roborock_voice_server.PKCS1_v1_5.new(recipient).decrypt(wire[:size], None)
        self.assertEqual(len(header), 32)
        codec = roborock_voice_server.AES.new(header[16:], roborock_voice_server.AES.MODE_CBC, header[:16])
        self.assertEqual(unpad(codec.decrypt(wire[size:]), 16), audio)
        self.assertNotEqual(params, roborock_voice_server.playback_params(audio, public))


class MockedPromptMonitorTest(unittest.IsolatedAsyncioTestCase):
    async def test_mocked_monitor_transitions_and_outputs(self):
        import prompts
        from unittest.mock import call

        recipient = roborock_voice_server.RSA.generate(1024)
        public = {"e": format(recipient.e, "x"), "n": format(recipient.n, "x")}
        states = iter([(8, 0), (5, 0), (5, 0), (10, 0), (5, 1), (6, 1), (8, 0)])
        played = []

        async def rpc(method, params=None):
            if method == "get_status":
                state, quiet = next(states)
                return dict(state=state, error_code=0, dnd_enabled=quiet)
            if method == "get_random_pkey":
                return {"pub_key": public}
            self.assertEqual(method, "play_audio")
            self.assertEqual(params["security"], {"cipher_suite": 1})
            played.append(params["audio"])
            return "ok"

        @asynccontextmanager
        async def connect(*, on_error=None):
            yield rpc, None

        with (patch.object(prompts, "connect", connect),
              patch.object(roborock_voice_server.asyncio, "sleep", AsyncMock()),
              patch.object(prompts, "encode_clip", return_value=b"mock-encoded") as encode,
              patch("sys.stdout", io.StringIO())):
            await prompts.watch(7, "robot")
        self.assertEqual(encode.call_args_list, [call(prompts.WAV / f"{n}.wav")
                                                for n in ("start", "pause", "charging")])
        self.assertEqual(len(set(played)), 3)


class VolumeTrialTest(unittest.IsolatedAsyncioTestCase):
    async def simulate(self, failure=None, quiet=0):
        self.level = 63
        self.events = []

        async def rpc(method, params=None):
            if method == "get_status":
                return {"state": 10, "error_code": 0, "dnd_enabled": quiet}
            if method == "get_sound_volume":
                return self.level
            if method == "change_sound_volume":
                self.level = params[0]
                self.events.append(self.level)
            elif method in ("test_sound_volume", "play_audio"):
                self.events.append((method, self.level))
                if method == "play_audio" and failure:
                    raise failure
            else:
                self.fail(method)
            return "ok"

        path = make_wav()
        self.addCleanup(path.unlink, missing_ok=True)
        audio = roborock_voice_server.encode_clip(path)
        duration = roborock_voice_server.clip_seconds(audio)
        with (patch.object(roborock_voice_server, "prepare_message", AsyncMock(return_value={})),
              patch.object(roborock_voice_server.asyncio, "sleep", AsyncMock()) as sleep,
              patch("sys.stdout", io.StringIO())):
            await roborock_voice_server.trial(rpc, audio)
            self.assertAlmostEqual(sleep.await_args_list[1].args[0], duration + 0.35, places=2)

    async def test_mute_and_restore(self):
        await self.simulate()
        self.assertEqual(self.events, [0, ("test_sound_volume", 0), 100, ("play_audio", 100), 0, 63])

    async def test_playback_error(self):
        with self.assertRaises(TimeoutError):
            await self.simulate(TimeoutError())
        self.assertEqual(self.events[-2:], [0, 63])

    async def test_interruption(self):
        with self.assertRaises(roborock_voice_server.asyncio.CancelledError):
            await self.simulate(roborock_voice_server.asyncio.CancelledError())
        self.assertEqual(self.events[-2:], [0, 63])

    async def test_quiet(self):
        with self.assertRaises(ValueError):
            await self.simulate(quiet=1)
        self.assertEqual(self.events, [])

    async def test_boost_monitor_sequence(self):
        import prompts
        levels = []
        states = iter([8, 5, 5, 5])

        async def rpc(method, params=None):
            if method == "get_status":
                return dict(state=next(states), error_code=0, dnd_enabled=0)
            if method == "get_sound_volume":
                return levels[-1] if levels else 78
            if method == "change_sound_volume":
                levels.append(params[0])
            elif method == "play_audio":
                self.assertEqual(levels[-1], 100)
            else:
                self.fail(method)
            return "ok"

        @asynccontextmanager
        async def connect(*, on_error=None):
            yield rpc, None

        with (patch.object(prompts, "connect", connect),
              patch.object(prompts, "CleaningDelay", return_value=Immediate()),
              patch.object(prompts, "encode_clip", return_value=b"mock-encoded"),
              patch.object(prompts, "play_boosted", AsyncMock(return_value="ok")),
              patch.object(roborock_voice_server, "prepare_message", AsyncMock(return_value={})),
              patch.object(roborock_voice_server.asyncio, "sleep", AsyncMock()),
              patch("sys.stdout", io.StringIO())):
            await prompts.watch(3, "boost")
        self.assertEqual(levels, [0, 78])


class StatusPushTest(unittest.TestCase):
    def test_pushes_and_responses(self):
        from types import SimpleNamespace
        import json

        def packet(dps):
            return SimpleNamespace(protocol=roborock_voice_server.Protocol.RPC_RESPONSE,
                                   payload=json.dumps({"dps": dps}).encode())

        self.assertIsNone(roborock_voice_server.matching_reply(packet({"121": 18}), 42))
        data = {"102": json.dumps({"id": 42, "result": [{"state": 18}]})}
        self.assertIsNone(roborock_voice_server.matching_reply(packet(data), 99))
        self.assertEqual(roborock_voice_server.matching_reply(packet(data), 42).data, [{"state": 18}])

    def test_bad_packets_and_transient_error_callback(self):
        from types import SimpleNamespace
        errors = []
        protocol = roborock_voice_server.Protocol.RPC_RESPONSE
        malformed = SimpleNamespace(protocol=protocol, payload=b"{")
        self.assertIsNone(roborock_voice_server.matching_reply(malformed, 1, errors.append))
        push = SimpleNamespace(protocol=protocol, payload=b'{"dps":{"120":"9"}}')
        self.assertIsNone(roborock_voice_server.matching_reply(push, 1, errors.append))
        self.assertEqual(errors, [9])
        other = SimpleNamespace(protocol=protocol, payload=b'{"dps":[]}')
        self.assertIsNone(roborock_voice_server.matching_reply(other, 1))

    def test_map_reply_uses_map_protocol_decoder_and_request_id(self):
        from types import SimpleNamespace
        calls = []

        def decode(message):
            calls.append(message)
            return SimpleNamespace(request_id=42, data=b"map bytes")

        message = SimpleNamespace(protocol=roborock_voice_server.Protocol.MAP_RESPONSE,
                                  payload=b"encrypted map")
        self.assertEqual(roborock_voice_server.matching_map_reply(message, 42, decode),
                         b"map bytes")
        self.assertEqual(calls, [message])
        self.assertIsNone(roborock_voice_server.matching_map_reply(message, 43, decode))

    def test_map_reply_ignores_non_map_packets(self):
        from types import SimpleNamespace
        decoder = lambda message: self.fail("map decoder called for RPC response")
        message = SimpleNamespace(protocol=roborock_voice_server.Protocol.RPC_RESPONSE,
                                  payload=b"status")
        self.assertIsNone(roborock_voice_server.matching_map_reply(message, 42, decoder))


class PlaybackGuardTest(unittest.IsolatedAsyncioTestCase):
    async def test_quiet_and_outdated_state_skip_without_playing(self):
        audio = make_ogg()
        rpc = AsyncMock(side_effect=[{"dnd_enabled": 1},
                                     {"dnd_enabled": 0, "state": 5, "error_code": 0}])
        with (patch.object(roborock_voice_server, "prepare_message", AsyncMock(return_value={})),
              patch.object(roborock_voice_server, "volume", AsyncMock())):
            quiet = await roborock_voice_server.play_boosted(rpc, audio)
            stale = await roborock_voice_server.play_boosted(
                rpc, audio, expected={"state": 10, "error_code": 0})
        self.assertEqual(quiet, "Skipped during quiet hours")
        self.assertEqual(stale, "Skipped outdated prompt")
        self.assertFalse(any(call.args[0] == "play_audio" for call in rpc.await_args_list))

    async def test_positioning_guard_and_invalid_volume(self):
        audio = make_ogg()
        rpc = AsyncMock(return_value={"dnd_enabled": 0, "state": 5, "error_code": 0,
                                      "is_locating": 0})
        with (patch.object(roborock_voice_server, "prepare_message", AsyncMock(return_value={})),
              patch.object(roborock_voice_server, "volume", AsyncMock())):
            result = await roborock_voice_server.play_boosted(
                rpc, audio, positioning=True,
                expected={"state": 5, "error_code": 0})
            with self.assertRaises(ValueError):
                await roborock_voice_server.play_boosted(rpc, audio, volume_level=True)
        self.assertEqual(result, "Skipped completed positioning")

    async def test_fake_rpc_play_failure_still_restores_muted_volume(self):
        audio = make_ogg()
        rpc = AsyncMock(side_effect=[{"dnd_enabled": 0, "state": 8, "error_code": 0},
                                     OSError("fake RPC failure")])
        levels = []

        async def fake_volume(_, level):
            levels.append(level)

        with (patch.object(roborock_voice_server, "prepare_message", AsyncMock(return_value={})),
              patch.object(roborock_voice_server, "volume", fake_volume)):
            with self.assertRaisesRegex(OSError, "fake RPC failure"):
                await roborock_voice_server.play_boosted(rpc, audio, volume_level=65)
        self.assertEqual(levels, [65, 0])


class RoomCycleTest(unittest.IsolatedAsyncioTestCase):
    async def simulate(self, states):
        import prompts
        statuses = iter(states)
        self.commands = []
        self.levels = []
        self.clips = []

        async def rpc(method, params=None):
            if method == "get_status":
                return dict(state=next(statuses), in_cleaning=3, dnd_enabled=0, error_code=0,
                            battery=96, clean_time=100, clean_area=2_000_000)
            if method == "change_sound_volume":
                self.levels.append(params[0])
            elif method == "get_sound_volume":
                return self.levels[-1] if self.levels else 72
            else:
                self.commands.append(method)
            return "ok"

        @asynccontextmanager
        async def connect(*, on_error=None):
            yield rpc, None

        async def record(_, path, **kwargs):
            self.clips.append(path.name)
            return "ok"

        with (patch.object(prompts, "connect", connect),
              patch.object(prompts, "CleaningDelay", return_value=Immediate()),
              patch.object(prompts, "encode_clip", lambda path: path),
              patch.object(prompts, "play_boosted", record),
              patch.object(roborock_voice_server.asyncio, "sleep", AsyncMock()),
              patch("sys.stdout", io.StringIO())):
            await prompts.watch(None, "boost", room_cycle=True)

    async def test_complete_cycle(self):
        await self.simulate([10, 18, 18, 6, 6, 15, 8, 8])
        self.assertEqual(self.commands, ["resume_segment_clean"])
        self.assertEqual(self.clips, ["resume_room.wav", "home.wav", "charging.wav"])
        self.assertEqual(self.levels, [0, 72])

    async def test_manual_pause(self):
        with self.assertRaises(RuntimeError):
            await self.simulate([10, 18, 10])
        self.assertEqual(self.commands, ["resume_segment_clean"])
        self.assertEqual(self.levels[-1], 72)

    async def test_no_job(self):
        with self.assertRaises(ValueError):
            await self.simulate([8])
        self.assertEqual(self.commands, [])


class Immediate:
    pending = None

    def select(self, current, clip, now):
        return clip


class DelayTest(unittest.TestCase):
    def test_wait_for_positioning(self):
        from prompts import CleaningDelay
        d = CleaningDelay()
        status = dict(state=5, error_code=0, dnd_enabled=0, is_locating=0)
        self.assertIsNone(d.select(status, "resume_clean", 0))
        self.assertIsNone(d.select(status, None, 7))
        self.assertIsNone(d.select(dict(status, is_locating=1), None, 9))
        self.assertIsNone(d.select(status, None, 11))
        self.assertEqual(d.select(status, None, 12), "resume_clean")
        self.assertIsNone(d.select(status, None, 13))

    def test_fault_supersedes_delayed_message(self):
        from prompts import CleaningDelay
        d = CleaningDelay()
        status = dict(state=5, error_code=0, dnd_enabled=0)
        self.assertIsNone(d.select(status, "start", 0))
        self.assertEqual(d.select(dict(status, error_code=9), "error9", 2), "error9")
        self.assertIsNone(d.select(status, None, 12))

    def test_button_pause_waits_and_expires(self):
        from prompts import CleaningDelay
        d = CleaningDelay()
        status = dict(state=10, error_code=0, dnd_enabled=0)
        self.assertIsNone(d.select(status, "pause", 0))
        self.assertIsNone(d.select(status, None, 2))
        self.assertEqual(d.select(status, None, 3), "pause")
        self.assertIsNone(d.select(status, None, 5))
        self.assertIsNone(d.select(status, "pause", 10))
        self.assertIsNone(d.select(dict(status, state=5), "resume_clean", 11))
        self.assertIsNone(d.select(dict(status, state=5), None, 14))
        self.assertEqual(d.select(dict(status, state=5), None, 19), "resume_clean")


class FaultEventTest(unittest.TestCase):
    def test_short_error_replaces_pause_once(self):
        from types import SimpleNamespace
        import prompts
        events = prompts.FaultNotifications()
        running = dict(state=5, error_code=0, dnd_enabled=0)
        stopped = dict(running, state=10)
        with patch("sys.stdout", io.StringIO()):
            for payload in (b'{"dps":{"120":3}}', b'{"dps":{"120":"0"}}'):
                packet = SimpleNamespace(protocol=roborock_voice_server.Protocol.RPC_RESPONSE, payload=payload)
                self.assertIsNone(roborock_voice_server.matching_reply(packet, 42, events.record))
        clip = events.recent(running, stopped)
        self.assertEqual(clip, "error3")
        delay = prompts.CleaningDelay()
        self.assertEqual(delay.select(stopped, clip, 10), "error3")
        self.assertIsNone(events.recent(stopped, stopped))

    def test_no_stale_or_duplicate_fault(self):
        import prompts
        events = prompts.FaultNotifications()
        stopped = dict(state=10, error_code=0, dnd_enabled=0)
        with patch("sys.stdout", io.StringIO()):
            events.record(3)
            self.assertIsNone(events.recent(dict(stopped, error_code=3), stopped))
            events.record(3)
            self.assertIsNone(events.recent(stopped, dict(stopped, state=5)))
            events.record(3)
            self.assertIsNone(events.recent(stopped, dict(stopped, dnd_enabled=1)))


class PositionTest(unittest.TestCase):
    def test_once_and_resume(self):
        from prompts import CleaningDelay
        d = CleaningDelay()
        status = dict(state=5, error_code=0, dnd_enabled=0, is_locating=1)
        self.assertIsNone(d.select(status, "resume_clean", 0))
        self.assertIsNone(d.select(status, None, 3))
        self.assertEqual(d.select(status, None, 4), "positioning")
        self.assertIsNone(d.select(status, None, 20))
        self.assertIsNone(d.select(dict(status, is_locating=0), None, 21))
        self.assertEqual(d.select(dict(status, is_locating=0), None, 24), "resume_clean")
        self.assertIsNone(d.select(status, None, 30))
        self.assertEqual(d.select(status, None, 35), "positioning")

    def test_return_home_waits_for_positioning(self):
        from prompts import CleaningDelay
        d = CleaningDelay()
        status = dict(state=6, error_code=0, dnd_enabled=0, is_locating=0)
        self.assertIsNone(d.select(status, "home", 0))
        self.assertIsNone(d.select(dict(status, is_locating=1), None, 4))
        self.assertEqual(d.select(dict(status, is_locating=1), None, 9), "positioning")
        self.assertIsNone(d.select(status, None, 10))
        self.assertEqual(d.select(status, None, 13), "home")

    def test_dock_cancels_home(self):
        from prompts import CleaningDelay
        d = CleaningDelay()
        status = dict(state=6, error_code=0, dnd_enabled=0, is_locating=0)
        self.assertIsNone(d.select(status, "home", 0))
        self.assertEqual(d.select(dict(status, state=8), "charging", 4), "charging")
        self.assertIsNone(d.select(dict(status, state=8), None, 10))
