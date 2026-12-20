import base64
import io
import json
import unittest
import tempfile
import wave
from pathlib import Path
from unittest.mock import Mock, patch

import tts


class TtsAdapterTest(unittest.TestCase):
    def test_generation_validation_and_context_filtering(self):
        for config in ({"engine": "none"}, {"engine": "unsupported"},
                       {"engine": "openai-compatible"},
                       {"engine": "openai-compatible", "url": "https://example.test",
                        "model": "m"}):
            with self.subTest(config=config), self.assertRaises(ValueError):
                tts.generate_text("home", {}, config)
        payload = {"choices": [{"message": {"content": "  Going home.  "}}]}
        with patch("tts.urllib.request.urlopen", return_value=io.BytesIO(
                json.dumps(payload).encode())) as open_url:
            result = tts.generate_text("home", {"room": "Kitchen", "ignored": object()}, {
                "engine": "openai-compatible", "base_url": "https://example.test/v1/",
                "model": "m", "prompt_template": "Announce {event}.", "key": "secret"})
        self.assertEqual(result, "Going home.")
        request = open_url.call_args.args[0]
        self.assertEqual(request.full_url, "https://example.test/v1/chat/completions")
        self.assertEqual(request.get_header("Authorization"), "Bearer secret")
        self.assertIn('"room": "Kitchen"', json.loads(request.data)["messages"][1]["content"])

    def test_generate_text_passes_reasoning_effort_and_ignores_thinking(self):
        response_data = {
            "choices": [{"message": {"content": [
                {"type": "thinking", "thinking": [{"type": "text", "text": "private trace"}]},
                {"type": "text", "text": "I found a cable."},
            ]}}]
        }
        with patch("tts.urllib.request.urlopen", return_value=io.BytesIO(
                json.dumps(response_data).encode())) as open_url:
            result = tts.generate_text("obstacle_detected", {"type": "cable"}, {
                "engine": "openai-compatible",
                "url": "https://example.test/chat/completions",
                "model": "small-model",
                "system": "Write a concise announcement.",
                "prompt_template": "Announce {event}. Context: {context}",
                "reasoning_effort": "none",
            })

        self.assertEqual(result, "I found a cable.")
        request = open_url.call_args.args[0]
        self.assertEqual(json.loads(request.data)["reasoning_effort"], "none")

    def test_mistral_tts_decodes_base64_wav(self):
        wav = b"RIFF\x04\x00\x00\x00WAVE"
        response_data = {"audio_data": base64.b64encode(wav).decode("ascii")}
        with patch("tts.urllib.request.urlopen", return_value=io.BytesIO(
                json.dumps(response_data).encode())) as open_url:
            result = tts.render_text("Hello there.", {
                "engine": "mistral",
                "base_url": "https://api.mistral.ai/v1",
                "model": "voxtral-mini-tts-3-0",
                "voice_id": "voice_478",
                "response_format": "wav",
            })

        self.assertEqual(result, wav)
        request = open_url.call_args.args[0]
        body = json.loads(request.data)
        self.assertEqual(request.full_url, "https://api.mistral.ai/v1/audio/speech")
        self.assertEqual(body["voice_id"], "voice_478")
        self.assertNotIn("voice", body)

    def test_mistral_tts_rejects_non_wav_response(self):
        response_data = {"audio_data": base64.b64encode(b"not wav").decode("ascii")}
        with patch("tts.urllib.request.urlopen", return_value=io.BytesIO(
                json.dumps(response_data).encode())):
            with self.assertRaisesRegex(ValueError, "did not return WAV"):
                tts.render_text("Hello there.", {
                    "engine": "mistral",
                    "model": "voxtral-mini-tts-3-0",
                    "voice_id": "voice_478",
                })

    def test_openai_compatible_tts_request_and_validation(self):
        wav = b"RIFF\x04\x00\x00\x00WAVE"
        with patch("tts.urllib.request.urlopen", return_value=io.BytesIO(wav)) as open_url:
            self.assertEqual(tts.render_text("hello", {
                "engine": "openai-compatible", "base_url": "https://example.test/v1",
                "model": "speech", "instructions": "Bright", "speed": 1.1,
                "key": "secret"}), wav)
        request = open_url.call_args.args[0]
        self.assertEqual(request.full_url, "https://example.test/v1/audio/speech")
        self.assertEqual(json.loads(request.data)["instructions"], "Bright")
        with self.assertRaises(ValueError):
            tts.render_text("hello", {"engine": "openai-compatible", "base_url": "https://x",
                                      "model": "m", "response_format": "mp3"})
        with patch("tts.urllib.request.urlopen", return_value=io.BytesIO(b"invalid")):
            with self.assertRaisesRegex(ValueError, "did not return a WAV"):
                tts.render_text("hello", {"engine": "openai-compatible", "url": "https://x",
                                          "model": "m"})

    def test_online_and_unknown_tts_engines(self):
        with patch("tts.urllib.request.urlopen", return_value=io.BytesIO(b"raw wav")) as open_url:
            self.assertEqual(tts.render_text("hello", {"engine": "online", "url": "https://x",
                                                         "voice": "en", "key": "abc"}), b"raw wav")
        self.assertIn("Bearer abc", open_url.call_args.args[0].get_header("Authorization"))
        for cfg in ({"engine": "none"}, {"engine": "unknown"}):
            with self.subTest(cfg=cfg), self.assertRaises(ValueError):
                tts.render_text("hello", cfg)

    def test_piper_model_missing_is_clear(self):
        with self.assertRaisesRegex(FileNotFoundError, "Piper voice model not found"):
            tts.render_text("hello", {"engine": "piper-local", "voice": "/missing/model.onnx"})

    def test_piper_local_synthesizes_wav_and_caches_voice(self):
        with tempfile.TemporaryDirectory() as temp:
            model = Path(temp) / "voice.onnx"
            model.touch()
            fake_voice = Mock()

            def synthesize(text, output, syn_config=None):
                output.setnchannels(1)
                output.setsampwidth(2)
                output.setframerate(22050)
                output.writeframes(b"\0\0" * 20)

            fake_voice.synthesize_wav.side_effect = synthesize
            with (patch("piper_tts.PiperVoice.load", return_value=fake_voice) as load,
                  patch("piper_tts.SynthesisConfig", return_value=object()),
                  patch.dict(tts._PIPER_VOICES, {}, clear=True)):
                config = {"engine": "piper-local", "voice": str(model),
                          "synthesis": {"length_scale": 1.0}}
                first = tts.render_text("Hello", config)
                second = tts.render_text("Again", config)
            self.assertTrue(first.startswith(b"RIFF"))
            self.assertTrue(second.startswith(b"RIFF"))
            load.assert_called_once_with(str(model.resolve()))
            self.assertEqual(fake_voice.synthesize_wav.call_count, 2)

    def test_generation_requires_key_env_when_configured(self):
        with patch.dict("os.environ", {}, clear=True):
            with self.assertRaisesRegex(ValueError, "API key environment variable"):
                tts.generate_text("home", {}, {
                    "engine": "openai-compatible", "url": "https://example.test",
                    "model": "m", "key_env": "ROBOROCK_TEST_MISSING_KEY",
                    "prompt_template": "Say {event}"})


if __name__ == "__main__":
    unittest.main()
