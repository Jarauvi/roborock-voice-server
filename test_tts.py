import base64
import io
import json
import unittest
from unittest.mock import patch

import tts


class TtsAdapterTest(unittest.TestCase):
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


if __name__ == "__main__":
    unittest.main()
