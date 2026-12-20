import unittest
from collections import deque
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from aiohttp import web

import voice_service
from map_events import Announcement


class VoiceServiceHelpersTest(unittest.TestCase):
    def test_safe_clip_names(self):
        for value in ("clip.wav", "a b.wav"):
            self.assertTrue(voice_service.clip_is_safe(value))
        for value in ("../clip.wav", "dir/clip.wav", "dir\\clip.wav", "clip.ogg", "clip.WAV"):
            self.assertFalse(voice_service.clip_is_safe(value))

    def test_redact_secrets_recursively(self):
        self.assertEqual(voice_service.redact_secrets({"api_key": "secret", "nested": [
            {"token": "abc", "name": "ok"}, {"key": ""}]}),
            {"api_key": "<configured>", "nested": [
                {"token": "<configured>", "name": "ok"}, {"key": ""}]})

    def test_current_map_id_and_queue_coalescing(self):
        self.assertEqual(voice_service.current_map_id({"map_status": 28}), 7)
        self.assertIsNone(voice_service.current_map_id({"map_status": "bad"}))
        queue = deque(maxlen=2)
        voice_service.enqueue_optional(queue, Announcement("cleaning_power_changed", "", {"fan": 1}))
        voice_service.enqueue_optional(queue, Announcement("cleaning_power_changed", "", {"fan": 2}))
        self.assertEqual([item.data for item in queue], [{"fan": 2}])
        voice_service.enqueue_optional(queue, Announcement("battery_low", "", {"battery": 10}))
        voice_service.enqueue_optional(queue, Announcement("battery_low", "", {"battery": 10}))
        self.assertEqual(len(queue), 2)

    def test_preview_plan_input_validation(self):
        with self.assertRaises(web.HTTPBadRequest):
            voice_service.preview_plan({"tts": {"engine": "none"}, "text": "Hi"})
        with self.assertRaises(web.HTTPBadRequest):
            voice_service.preview_plan({"clip": "../secret.wav"})
        with self.assertRaises(web.HTTPBadRequest):
            voice_service.preview_plan({"text": "  "})

    def test_output_candidates_preserve_fallback_order(self):
        resolved = {"kind": "ai", "event": "home", "fallbacks": [
            {"kind": "text"}, {"kind": "audio"}]}
        self.assertEqual([item["kind"] for item in voice_service.output_candidates(resolved)],
                         ["ai", "text", "audio"])


class PreviewHttpTest(unittest.IsolatedAsyncioTestCase):
    async def test_resolve_endpoint_does_not_connect_to_robot(self):
        request = SimpleNamespace(json=AsyncMock(return_value={
            "event": "home", "context": {"room_name": "Hall"}, "room_id": "4"}))
        resolved = {"kind": "text", "event": "home", "context": {"room_name": "Hall"}}
        with (patch.object(voice_service, "resolve_request", return_value=resolved),
              patch.object(voice_service, "connect", side_effect=AssertionError("robot I/O"))):
            response = await voice_service.handle_resolve(request)
        self.assertEqual(response.status, 200)
        self.assertIn(b'"kind": "text"', response.body)

    async def test_resolve_endpoint_rejects_bad_event_context_and_room(self):
        for body in ({"context": {}}, {"event": "home", "context": []},
                     {"event": "home", "room_id": "kitchen"}):
            request = SimpleNamespace(json=AsyncMock(return_value=body))
            with self.subTest(body=body), self.assertRaises(web.HTTPBadRequest):
                await voice_service.handle_resolve(request)

    async def test_set_volume_validates_before_connecting(self):
        for level in (True, -1, 101, 2.5):
            request = SimpleNamespace(json=AsyncMock(return_value={"level": level}))
            with self.subTest(level=level), self.assertRaises(web.HTTPBadRequest):
                await voice_service.handle_set_volume(request)

    async def test_set_volume_uses_rpc_when_valid(self):
        request = SimpleNamespace(json=AsyncMock(return_value={"level": 40}))
        rpc = AsyncMock()

        @asynccontextmanager
        async def fake_connect():
            yield rpc, None

        with (patch.object(voice_service, "connect", fake_connect),
              patch.object(voice_service, "volume", AsyncMock()) as volume):
            response = await voice_service.handle_set_volume(request)
        volume.assert_awaited_once_with(rpc, 40)
        self.assertEqual(response.body, b'{"volume": 40}')

    async def test_preview_returns_mocked_tts_wav_without_robot_connection(self):
        wav = b"RIFF\x04\x00\x00\x00WAVE"
        request = SimpleNamespace(json=AsyncMock(return_value={"text": "Hello"}))
        resolved = {"kind": "text", "text": "Hello", "event": "preview", "fallbacks": []}
        with (patch.object(voice_service, "preview_plan", return_value=resolved),
              patch.object(voice_service, "candidate_wav", AsyncMock(return_value=(wav, "Hello"))),
              patch.object(voice_service, "connect", side_effect=AssertionError("robot I/O"))):
            response = await voice_service.handle_preview(request)
        self.assertEqual(response.body, wav)
        self.assertEqual(response.content_type, "audio/wav")
        self.assertEqual(response.headers["X-Roborock-Voice-Output"], "text")
        self.assertEqual(response.headers["X-Roborock-Voice-Text"], "Hello")

    async def test_preview_falls_back_when_tts_candidate_fails(self):
        request = SimpleNamespace(json=AsyncMock(return_value={"event": "charging_complete"}))
        resolved = {"kind": "ai", "event": "charging_complete", "fallbacks": [{"kind": "audio"}]}
        wav = b"RIFF\x04\x00\x00\x00WAVE"
        with (patch.object(voice_service, "preview_plan", return_value=resolved),
              patch.object(voice_service, "candidate_wav", AsyncMock(
                  side_effect=[RuntimeError("offline provider"), (wav, None)])),
              patch("builtins.print")):
            response = await voice_service.handle_preview(request)
        self.assertEqual(response.headers["X-Roborock-Voice-Output"], "audio")

    async def test_preview_returns_last_fallback_failure(self):
        request = SimpleNamespace(json=AsyncMock(return_value={"event": "home"}))
        resolved = {"kind": "text", "event": "home", "fallbacks": [{"kind": "audio"}]}
        with (patch.object(voice_service, "preview_plan", return_value=resolved),
              patch.object(voice_service, "candidate_wav", AsyncMock(
                  side_effect=[RuntimeError("TTS down"), OSError("missing WAV")])),
              patch("builtins.print")):
            with self.assertRaisesRegex(OSError, "missing WAV"):
                await voice_service.handle_preview(request)


class PreparedAnnouncementTest(unittest.IsolatedAsyncioTestCase):
    async def test_prepare_audio_creates_encoded_payload_and_cleans_temp_file(self):
        resolved = {"kind": "text", "text": "Hello", "event": "home"}
        path_holder = []

        def encode(path):
            path_holder.append(Path(path))
            self.assertEqual(Path(path).read_bytes(), b"wav bytes")
            return b"encoded"

        with (patch.object(voice_service, "candidate_wav", AsyncMock(return_value=(b"wav bytes", "Hello"))),
              patch.object(voice_service, "encode_clip", side_effect=encode)):
            prepared = await voice_service.prepare_resolved(resolved)
        self.assertEqual(prepared, (b"encoded", "tts:Hello"))
        self.assertFalse(path_holder[0].exists())

    async def test_prepare_resolved_uses_audio_fallback_after_provider_failure(self):
        resolved = {"kind": "ai", "event": "home", "fallbacks": [{
            "kind": "audio", "file": "home.wav"}]}
        with (patch.object(voice_service, "candidate_wav", AsyncMock(
                side_effect=[RuntimeError("provider unavailable"), (b"WAV", None)])),
              patch.object(voice_service, "encode_clip", return_value=b"encoded"),
              patch("builtins.print")):
            prepared = await voice_service.prepare_resolved(resolved)
        self.assertEqual(prepared, (b"encoded", "home.wav"))

    async def test_no_output_is_skipped_without_lock_or_rpc(self):
        with (patch.object(voice_service.server_config, "playback_lock",
                           side_effect=AssertionError("lock should not be acquired")),
              patch.object(voice_service, "play_boosted", AsyncMock(
                           side_effect=AssertionError("no output should not play")))):
            result = await voice_service.play_prepared(None, (None, None), {}, {})
        self.assertEqual(result, ("skipped: no output configured", None))


if __name__ == "__main__":
    unittest.main()
