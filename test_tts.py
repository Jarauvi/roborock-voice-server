import base64
import io
import json
import unittest
import tempfile
import urllib.error
import wave
from pathlib import Path
from unittest.mock import Mock, patch

import tts


class TtsAdapterTest(unittest.TestCase):
    def test_http_errors_include_bounded_provider_detail_and_redact_keys(self):
        error = urllib.error.HTTPError(
            "https://provider.test", 422, "Unprocessable Entity", {},
            io.BytesIO(b'{"detail":"invalid model; api_key=sk-secret-value"}'))
        with patch("tts.urllib.request.urlopen", side_effect=error):
            with self.assertRaisesRegex(RuntimeError, r'HTTP 422.*invalid model.*api_key=\[redacted\]'):
                tts.generate_text("home", {}, {
                    "engine": "openai-compatible", "url": "https://provider.test",
                    "model": "bad", "prompt_template": "say {event}"})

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

    def test_mistral_tts_passes_provider_specific_options(self):
        wav = b"RIFF\x04\x00\x00\x00WAVE"
        response_data = {"audio_data": base64.b64encode(wav).decode("ascii")}
        with patch("tts.urllib.request.urlopen", return_value=io.BytesIO(
                json.dumps(response_data).encode())) as open_url:
            tts.render_text("Roborock", {
                "engine": "mistral", "model": "voxtral-mini-tts-3-0",
                "voice_id": "voice_478", "expressiveness": 4,
                "phoneme_hints": {"Ropso": ["ɹ", "ɑ", "p", "s", "oʊ"]},
                "watermarking": True,
            })
        body = json.loads(open_url.call_args.args[0].data)
        self.assertEqual(body["expressiveness"], 4)
        self.assertEqual(body["phoneme_hints"]["Ropso"][0], "ɹ")
        self.assertTrue(body["watermarking"])

    def test_mistral_rejects_bad_expressiveness(self):
        for value in (0, 4.1, 5, True, "4"):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "expressiveness"):
                tts.render_text("hello", {
                    "engine": "mistral", "model": "voxtral-mini-tts-3-0",
                    "voice_id": "voice_478", "expressiveness": value,
                })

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

    def test_elevenlabs_adapter_wav_and_voice_settings(self):
        wav = b"RIFF\x04\x00\x00\x00WAVE"
        with patch("tts.urllib.request.urlopen", return_value=io.BytesIO(wav)) as open_url:
            self.assertEqual(tts.render_text("Hello & welcome", {
                "engine": "elevenlabs", "voice_id": "voice/id",
                "model": "eleven_multilingual_v2", "key": "secret",
                "voice_settings": {"stability": 0.4, "speed": 1.1,
                                   "use_speaker_boost": True},
            }), wav)
        request = open_url.call_args.args[0]
        self.assertIn("/text-to-speech/voice%2Fid?output_format=wav_24000", request.full_url)
        self.assertEqual(request.get_header("Xi-api-key"), "secret")
        body = json.loads(request.data)
        self.assertEqual(body["text"], "Hello & welcome")
        self.assertEqual(body["voice_settings"]["speed"], 1.1)

    def test_elevenlabs_requires_wav_and_rejects_bad_settings(self):
        with self.assertRaisesRegex(ValueError, "WAV format"):
            tts.render_text("hello", {"engine": "elevenlabs", "voice_id": "v",
                                       "output_format": "mp3_44100_128"})
        with self.assertRaisesRegex(ValueError, "unsupported ElevenLabs"):
            tts.render_text("hello", {"engine": "elevenlabs", "voice_id": "v",
                                       "voice_settings": {"expressiveness": 3}})
        with patch("tts.urllib.request.urlopen", return_value=io.BytesIO(b"mp3")):
            with self.assertRaisesRegex(ValueError, "did not return WAV"):
                tts.render_text("hello", {"engine": "elevenlabs", "voice_id": "v"})

    def test_azure_speech_ssml_options_and_wav_output(self):
        wav = b"RIFF\x04\x00\x00\x00WAVE"
        with patch("tts.urllib.request.urlopen", return_value=io.BytesIO(wav)) as open_url:
            self.assertEqual(tts.render_text("A < B & C", {
                "engine": "azure-speech", "region": "eastus2", "key": "secret",
                "voice": "en-US-AriaNeural", "locale": "en-US",
                "style": "cheerful", "style_degree": 1.2, "role": "YoungAdultFemale",
                "rate": "+10%", "pitch": "+5%", "volume": "+0dB",
            }), wav)
        request = open_url.call_args.args[0]
        self.assertEqual(request.full_url,
                         "https://eastus2.tts.speech.microsoft.com/cognitiveservices/v1")
        self.assertEqual(request.get_header("Ocp-apim-subscription-key"), "secret")
        self.assertEqual(request.get_header("X-microsoft-outputformat"),
                         "riff-24khz-16bit-mono-pcm")
        body = request.data.decode()
        self.assertIn("A &lt; B &amp; C", body)
        self.assertIn('styledegree="1.2"', body)
        self.assertIn('rate="+10%"', body)

    def test_azure_speech_validates_wav_format_and_response(self):
        with self.assertRaisesRegex(ValueError, "RIFF PCM"):
            tts.render_text("hello", {"engine": "azure-speech", "region": "eastus",
                                       "output_format": "audio-24khz-48kbitrate-mono-mp3"})
        with patch("tts.urllib.request.urlopen", return_value=io.BytesIO(b"not wav")):
            with self.assertRaisesRegex(ValueError, "did not return RIFF/WAV"):
                tts.render_text("hello", {"engine": "azure-speech", "region": "eastus"})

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
