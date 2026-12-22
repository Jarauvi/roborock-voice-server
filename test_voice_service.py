import asyncio
import unittest
from collections import deque
from contextlib import asynccontextmanager
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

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

    def test_map_polling_supports_pin_and_go_objects_only(self):
        self.assertIn(voice_service.State.going_to_target, voice_service.MAP_POLLING_STATES)
        self.assertTrue(voice_service.map_announcement_allowed(
            voice_service.State.going_to_target, "obstacle_detected"))
        self.assertFalse(voice_service.map_announcement_allowed(
            voice_service.State.going_to_target, "room_entered"))
        self.assertTrue(voice_service.map_announcement_allowed(
            voice_service.State.cleaning, "room_entered"))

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

    def test_preview_plan_clip_text_override_and_bad_tts_type(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "clips").mkdir()
            (root / "clips" / "hello.wav").write_bytes(b"fixture")
            with (patch.object(voice_service, "active_set_name", return_value="default"),
                  patch.object(voice_service, "set_dir", return_value=root)):
                clip = voice_service.preview_plan({"clip": "hello.wav"})
            self.assertEqual(clip["file"], "hello.wav")

        with patch.object(voice_service, "resolve_request", return_value={
                "kind": "ai", "tts": "invalid"}):
            with self.assertRaises(web.HTTPBadRequest) as error:
                voice_service.preview_plan({"event": "home", "text": "Hi"})
        self.assertIn("tts must be an object", error.exception.text)

    def test_preview_plan_rejects_clip_missing_file_and_non_object_context(self):
        with self.assertRaises(web.HTTPBadRequest):
            voice_service.preview_plan({"event": "home", "context": []})
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "clips").mkdir()
            with (patch.object(voice_service, "active_set_name", return_value="default"),
                  patch.object(voice_service, "set_dir", return_value=root)):
                with self.assertRaises(web.HTTPNotFound):
                    voice_service.preview_plan({"clip": "missing.wav"})

    def test_resolve_request_adds_error_context_and_obstacle_aliases(self):
        with patch.object(voice_service.rooms, "resolve_announcement", return_value={}) as resolve:
            voice_service.resolve_request("error3", {})
            self.assertEqual(resolve.call_args.kwargs["context"], {"error_code": 3})
            voice_service.resolve_request("obstacle_detected", {"type": 1}, room_id=7)
            args = resolve.call_args.kwargs
        self.assertEqual(args["alt_keys"][0], "obstacle_detected_7")
        self.assertTrue(any(item.startswith("type_1") for item in args["alt_keys"]))

    def test_resolve_request_selects_maintenance_component_and_threshold_alias(self):
        with patch.object(voice_service.rooms, "resolve_announcement", return_value={}) as resolve:
            voice_service.resolve_request("maintenance_status", {
                "component": "side_brush", "threshold": 10,
                "remaining_percent": 9,
            })
        self.assertEqual(resolve.call_args.kwargs["alt_keys"],
                         ["maintenance_status_side_brush_10pct"])

    def test_candidate_wav_reads_only_selected_clip_from_voice_set(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "clips").mkdir()
            (root / "clips" / "safe.wav").write_bytes(b"fixture")
            with patch.object(voice_service, "set_dir", return_value=root):
                result = asyncio.run(voice_service.candidate_wav({
                    "kind": "audio", "set": "default", "file": "safe.wav"}))
        self.assertEqual(result, (b"fixture", None))

    def test_clip_resolver_checks_exact_clip_or_event_audio(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "clips").mkdir()
            clip = root / "clips" / "pause.wav"
            clip.write_bytes(b"wav")
            with (patch.object(voice_service, "active_set_name", return_value="default"),
                  patch.object(voice_service, "set_dir", return_value=root)):
                path, label = voice_service.resolve_clip("pause.wav", None)
            self.assertEqual((path, label), (clip, "pause.wav"))
            with (patch.object(voice_service, "active_set_name", return_value="default"),
                  patch.object(voice_service, "set_dir", return_value=root),
                  patch.object(voice_service.rooms, "resolve_event_announcement",
                               return_value={"kind": "audio", "file": "pause.wav"})):
                path, label = voice_service.resolve_clip("", "pause")
                with self.assertRaises(web.HTTPBadRequest):
                    voice_service.resolve_clip("../pause.wav", None)
            self.assertEqual((path, label), (clip, "pause"))

    def test_remember_monitor_event_is_opt_in_and_write_errors_are_contained(self):
        memory = SimpleNamespace(record=Mock())
        voice_service.remember_monitor_event(memory, {}, "pause", {})
        memory.record.assert_not_called()
        config = {"idle_monologue": {"remember_events": True, "memory_days": 3}}
        voice_service.remember_monitor_event(memory, config, "error3", {"error_code": 3},
                                             {"room_name": "Hall"})
        memory.record.assert_called_once_with("error3", {"error_code": 3},
                                              location={"room_name": "Hall"}, retention_days=3)
        memory.record.side_effect = OSError("read-only")
        with patch("builtins.print"):
            voice_service.remember_monitor_event(memory, config, "pause")


class PreviewHttpTest(unittest.IsolatedAsyncioTestCase):
    async def test_preview_rejects_non_object_and_event_without_output(self):
        with self.assertRaises(web.HTTPBadRequest):
            await voice_service.handle_preview(
                SimpleNamespace(json=AsyncMock(return_value=["not", "an", "object"])))
        request = SimpleNamespace(json=AsyncMock(return_value={"event": "unconfigured"}))
        with (patch.object(voice_service, "preview_plan", return_value={
                "kind": "none", "event": "unconfigured"}),
              self.assertRaises(web.HTTPBadRequest)):
            await voice_service.handle_preview(request)

    async def test_render_text_wav_handles_disabled_ai_and_bad_renderer_output(self):
        self.assertEqual(await voice_service.render_text_wav({
            "kind": "text", "text": "Hi", "tts": {"engine": "none"}}), (None, None))
        self.assertEqual(await voice_service.render_text_wav({
            "kind": "ai", "event": "home", "ai": {"engine": "none"},
            "tts": {"engine": "piper-local"}}), (None, None))
        with patch.object(voice_service.tts, "render_text", return_value=b"not wav"):
            with self.assertRaisesRegex(ValueError, "did not return WAV"):
                await voice_service.render_text_wav({
                    "kind": "text", "text": "Hi", "tts": {"engine": "mock"}})

    async def test_render_text_wav_passes_selected_ai_prompt(self):
        wav = b"RIFF\x04\x00\x00\x00WAVE"
        with (patch.object(voice_service.tts, "generate_text", return_value="Generated") as generate,
              patch.object(voice_service.tts, "render_text", return_value=wav) as render):
            output, text = await voice_service.render_text_wav({
                "kind": "ai", "event": "home", "context": {"room_name": "Hall"},
                "ai": {"engine": "openai-compatible", "prompt_template": "Old prompt"},
                "ai_prompt": "New prompt", "tts": {"engine": "piper-local"}})
        self.assertEqual((output, text), (wav, "Generated"))
        self.assertEqual(generate.call_args.args[2]["prompt_template"], "New prompt")
        render.assert_called_once_with("Generated", {"engine": "piper-local"})

    async def test_idle_announcement_routes_room_context(self):
        announcement = voice_service.Announcement("idle_monologue", "", {
            "recent_memories": "None", "room_id": 7, "room_name": "Kitchen",
            "map_id": 2, "x": 100, "y": 200,
        })
        with (patch.object(voice_service, "resolve_request", return_value={"kind": "ai"}) as resolve,
              patch.object(voice_service, "play_resolved", AsyncMock(return_value=("ok", None))),
              patch("builtins.print")):
            await voice_service.deliver_announcement(
                None, announcement, {}, excluded_audio={"idle_monologue_1.wav"})
        self.assertEqual(resolve.call_args.args,
                         ("idle_monologue", announcement.data, 7))
        self.assertEqual(resolve.call_args.kwargs["excluded_audio"],
                         {"idle_monologue_1.wav"})

    def test_idle_context_includes_available_map_location(self):
        self.assertEqual(voice_service.idle_monologue_context(
            "Recent event", {"map_id": 2, "x": 100, "y": 200,
                             "room_id": 7, "room_name": "Kitchen"}), {
                                 "recent_memories": "Recent event", "map_id": 2,
                                 "x": 100, "y": 200, "room_id": 7,
                                 "room_name": "Kitchen"})
        self.assertEqual(voice_service.idle_monologue_context("Recent event", {}),
                         {"recent_memories": "Recent event"})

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


class ApiConfigRoutesTest(unittest.IsolatedAsyncioTestCase):
    async def test_status_and_volume_get_routes_use_mocked_rpc(self):
        rpc = AsyncMock(side_effect=[{"state": 8}, 48, {"language": "en"}, 48])

        @asynccontextmanager
        async def fake_connect():
            yield rpc, None

        with (patch.object(voice_service, "connect", fake_connect),
              patch.object(voice_service, "active_set_name", return_value="default")):
            status = await voice_service.handle_status(None)
            volume_response = await voice_service.handle_get_volume(None)
        self.assertIn(b'"state": 8', status.body)
        self.assertIn(b'"volume": 48', volume_response.body)

    async def test_set_listing_and_active_set_routes(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "zeta").mkdir()
            (root / "alpha").mkdir()
            with (patch.object(voice_service, "SETS_DIR", root),
                  patch.object(voice_service, "active_set_name", return_value="alpha")):
                listing = await voice_service.handle_list_sets(None)
                active = await voice_service.handle_active_set(None)
        self.assertEqual(listing.body, b'{"sets": ["alpha", "zeta"], "active": "alpha"}')
        self.assertEqual(active.body, b'{"active": "alpha"}')

    async def test_activate_set_writes_selected_set_and_rejects_unknown(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "custom").mkdir()
            active_file = root / "active.txt"
            request = SimpleNamespace(json=AsyncMock(return_value={"set": "custom"}))
            with (patch.object(voice_service, "SETS_DIR", root),
                  patch.object(voice_service, "ACTIVE_FILE", active_file)):
                response = await voice_service.handle_activate_set(request)
                with self.assertRaises(web.HTTPBadRequest):
                    await voice_service.handle_activate_set(
                        SimpleNamespace(json=AsyncMock(return_value={"set": "../escape"})))
                self.assertEqual(active_file.read_text(), "custom\n")
                self.assertIn(b'"active": "custom"', response.body)

    async def test_events_route_adds_clip_metadata_and_redacts_keys(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "clips.json").write_text('{"beep.wav":{"text":"Beep"}}')
            data = {"home": {"audio": ["beep.wav"], "key": "secret"}}
            with (patch.object(voice_service, "active_set_name", return_value="default"),
                  patch.object(voice_service, "set_dir", return_value=root),
                  patch.object(voice_service.rooms, "load_events_raw", return_value=data)):
                response = await voice_service.handle_events(None)
        self.assertIn(b'"text": "Beep"', response.body)
        self.assertIn(b'"key": "<configured>"', response.body)

    async def test_events_route_handles_obstacle_default_and_variants(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "clips.json").write_text(
                '{"default.wav":{"text":"Default"},"cable.wav":{"text":"Cable"}}')
            events = {"obstacle_detected": {"enabled": True,
                      "default": {"audio": ["default.wav"]},
                      "by_type": {"type_1": {"audio": ["cable.wav"]}}}}
            with (patch.object(voice_service, "active_set_name", return_value="default"),
                  patch.object(voice_service, "set_dir", return_value=root),
                  patch.object(voice_service.rooms, "load_events_raw", return_value=events)):
                response = await voice_service.handle_events(None)
        self.assertIn(b'"text": "Default"', response.body)
        self.assertIn(b'"text": "Cable"', response.body)

    async def test_rooms_and_event_update_routes(self):
        request = SimpleNamespace(match_info={"event": "home"},
                                  json=AsyncMock(return_value={"tts": ["Going home"]}))
        with (patch.object(voice_service, "active_set_name", return_value="default"),
              patch.object(voice_service.rooms, "update_event", return_value={"tts": ["Going home"]}) as update,
              patch.object(voice_service.rooms, "load_rooms", return_value={"rooms": {}})):
            updated = await voice_service.handle_update_event(request)
            listed = await voice_service.handle_rooms(None)
        update.assert_called_once_with("home", {"tts": ["Going home"]})
        self.assertIn(b'"event": "home"', updated.body)
        self.assertIn(b'"rooms": {}', listed.body)

    async def test_map_rooms_route_uses_mocked_rpc_and_filters_selected_map(self):
        rpc = AsyncMock(side_effect=[{"map_status": 28}, [{"map_info": [
            {"map_flag": 6, "rooms": [{"id": 99, "name": "Other"}]},
            {"map_flag": 7, "rooms": [{"id": 2, "name": "Kitchen"}]},
        ]}]])

        @asynccontextmanager
        async def fake_connect():
            yield rpc, None

        with patch.object(voice_service, "connect", fake_connect):
            response = await voice_service.handle_map_rooms(None)
        self.assertEqual(response.body,
                         b'{"map_id": 7, "rooms": [{"id": 2, "name": "Kitchen"}]}')

    async def test_robot_status_gathers_status_volume_and_sound(self):
        rpc = AsyncMock(side_effect=[{"state": 8}, 30, {"language": "en"}])
        with patch.object(voice_service, "active_set_name", return_value="default"):
            result = await voice_service.robot_status(rpc)
        self.assertEqual(result["status"], {"state": 8})
        self.assertEqual(result["volume"], 30)
        self.assertEqual(result["sound"], {"language": "en"})
        self.assertEqual(rpc.await_count, 3)

    async def test_play_route_honors_quiet_hours_without_preparing_audio(self):
        request = SimpleNamespace(json=AsyncMock(return_value={"event": "home"}))
        rpc = AsyncMock(return_value={"dnd_enabled": 1})

        @asynccontextmanager
        async def fake_connect():
            yield rpc, None

        with (patch.object(voice_service, "connect", fake_connect),
              patch.object(voice_service, "resolve_request", return_value={
                  "event": "home", "kind": "text", "set": "default"}),
              patch.object(voice_service, "play_resolved", AsyncMock(
                  side_effect=AssertionError("quiet hours must skip")))):
            response = await voice_service.handle_play(request)
        self.assertIn(b'"reason": "quiet hours"', response.body)
        self.assertEqual(rpc.await_args.args[0], "get_status")

    async def test_announce_skips_empty_and_quiet_announcements(self):
        empty_request = SimpleNamespace(json=AsyncMock(return_value={"event": "home"}))
        with patch.object(voice_service, "resolve_request", return_value={
                "kind": "none", "event": "home"}):
            empty = await voice_service.handle_announce(empty_request)
        self.assertIn(b'"reason": "no output configured"', empty.body)

        quiet_request = SimpleNamespace(json=AsyncMock(return_value={"event": "home"}))
        rpc = AsyncMock(return_value={"dnd_enabled": 1})

        @asynccontextmanager
        async def fake_connect():
            yield rpc, None

        with (patch.object(voice_service, "connect", fake_connect),
              patch.object(voice_service, "resolve_request", return_value={
                  "kind": "audio", "event": "home", "set": "default"}),
              patch.object(voice_service, "play_resolved", AsyncMock(
                  side_effect=AssertionError("quiet hours must skip")))):
            quiet = await voice_service.handle_announce(quiet_request)
        self.assertIn(b'"reason": "quiet hours"', quiet.body)

    async def test_announce_rejects_invalid_event_or_context(self):
        for body in ({"event": 4}, {"event": "home", "context": []}):
            request = SimpleNamespace(json=AsyncMock(return_value=body))
            with self.subTest(body=body), self.assertRaises(web.HTTPBadRequest):
                await voice_service.handle_announce(request)

    async def test_play_route_rejects_unsafe_and_missing_clip_without_robot_connect(self):
        for clip in ("../escape.wav", "missing.wav"):
            request = SimpleNamespace(json=AsyncMock(return_value={"clip": clip}))
            with tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                (root / "clips").mkdir()
                with (patch.object(voice_service, "active_set_name", return_value="default"),
                      patch.object(voice_service, "set_dir", return_value=root),
                      patch.object(voice_service, "connect",
                                   side_effect=AssertionError("must fail before robot I/O"))):
                    with self.subTest(clip=clip), self.assertRaises(
                            web.HTTPBadRequest if clip.startswith("..") else web.HTTPNotFound):
                        await voice_service.handle_play(request)

    async def test_room_update_route_redacts_returned_secrets(self):
        request = SimpleNamespace(match_info={"room_id": "7"},
                                  json=AsyncMock(return_value={"name": "Kitchen"}))
        with (patch.object(voice_service, "active_set_name", return_value="default"),
              patch.object(voice_service.rooms, "update_room", return_value={
                  "name": "Kitchen", "api_key": "secret"}) as update):
            response = await voice_service.handle_update_room(request)
        update.assert_called_once_with(7, {"name": "Kitchen"})
        self.assertIn(b'"api_key": "<configured>"', response.body)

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

    async def test_play_prepared_uses_shared_lock_and_configured_volume(self):
        @asynccontextmanager
        async def fake_lock():
            yield

        rpc = object()
        with (patch.object(voice_service.server_config, "playback_lock", fake_lock),
              patch.object(voice_service.server_config, "load",
                           return_value={"announcement_volume": 62}),
              patch.object(voice_service, "play_boosted", AsyncMock(return_value="ok")) as play):
            result = await voice_service.play_prepared(
                rpc, (b"encoded", "home.wav"), {"event": "home"},
                {"state": 8, "error_code": 0})
        self.assertEqual(result, ("ok", "home.wav"))
        play.assert_awaited_once_with(rpc, b"encoded",
                                      expected={"state": 8, "error_code": 0},
                                      positioning=False, volume_level=62)


if __name__ == "__main__":
    unittest.main()
