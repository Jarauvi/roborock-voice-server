import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import server_setup


class VoiceSetSetupTest(unittest.TestCase):
    def test_bootstrap_installs_default_without_overwriting_existing_set_or_selection(self):
        with tempfile.TemporaryDirectory() as temp:
            sets_dir = Path(temp)
            private = sets_dir / "private"
            private.mkdir()
            marker = private / "events.json"
            marker.write_text('{"events": {"private_event": {"tts": ["Keep me"]}}}')
            (sets_dir / "active.txt").write_text("private\n")

            server_setup.bootstrap_default_set(sets_dir)

            default = Path(server_setup.__file__).resolve().parent / "voice-sets" / "default"
            for name in ("settings.json", "events.json", "rooms.json"):
                self.assertEqual(json.loads((sets_dir / "default" / name).read_text()),
                                 json.loads((default / name).read_text()))
            self.assertEqual((sets_dir / "active.txt").read_text(), "private\n")
            self.assertEqual(marker.read_text(),
                             '{"events": {"private_event": {"tts": ["Keep me"]}}}')

    def test_bootstrap_selects_default_only_for_new_or_invalid_active_pointer(self):
        with tempfile.TemporaryDirectory() as temp:
            sets_dir = Path(temp)
            server_setup.bootstrap_default_set(sets_dir)
            self.assertEqual((sets_dir / "active.txt").read_text(), "default\n")
            (sets_dir / "active.txt").write_text("missing\n")
            server_setup.bootstrap_default_set(sets_dir)
            self.assertEqual((sets_dir / "active.txt").read_text(), "default\n")

    def test_menu_can_switch_to_default_and_exit(self):
        with tempfile.TemporaryDirectory() as temp:
            sets_dir = Path(temp)
            for name in ("default", "private"):
                directory = sets_dir / name
                directory.mkdir()
                (directory / "events.json").write_text('{"events": {}}')
            (sets_dir / "active.txt").write_text("private\n")
            with patch.object(server_setup, "choose", side_effect=[0, 0, 10]):
                server_setup.menu("private", sets_dir, sets_dir)
            self.assertEqual((sets_dir / "active.txt").read_text(), "default\n")

    def test_configure_tts_writes_elevenlabs_settings(self):
        with tempfile.TemporaryDirectory() as temp:
            sets_dir = Path(temp)
            voice_set = sets_dir / "default"
            voice_set.mkdir()
            (voice_set / "settings.json").write_text(json.dumps({
                "speech": {"engine": "none"}, "text_generation": {"engine": "none"},
            }))
            with (patch.object(server_setup, "choose", return_value=3),
                  patch.object(server_setup, "ask", side_effect=[
                      "https://api.elevenlabs.io/v1", "voice-123", "eleven_multilingual_v2"]),
                  patch.object(server_setup, "optional_float", side_effect=[0.4, 0.8, 0.1, 1.05]),
                  patch.object(server_setup, "yes_no", return_value=True),
                  patch.object(server_setup, "configure_api_auth",
                               return_value={"key_env": "ELEVENLABS_API_KEY"})):
                server_setup.configure_tts("default", sets_dir, sets_dir)

            config = json.loads((voice_set / "settings.json").read_text())
            speech = config["speech"]
            self.assertEqual(speech["engine"], "elevenlabs")
            self.assertEqual(speech["voice_id"], "voice-123")
            self.assertEqual(speech["voice_settings"]["speed"], 1.05)
            self.assertTrue(speech["voice_settings"]["use_speaker_boost"])
            self.assertEqual(speech["key_env"], "ELEVENLABS_API_KEY")

    def test_configure_tts_writes_azure_ssml_settings(self):
        with tempfile.TemporaryDirectory() as temp:
            sets_dir = Path(temp)
            voice_set = sets_dir / "default"
            voice_set.mkdir()
            (voice_set / "settings.json").write_text(json.dumps({
                "speech": {"engine": "none"}, "text_generation": {"engine": "none"},
            }))
            with (patch.object(server_setup, "choose", return_value=4),
                  patch.object(server_setup, "ask", side_effect=[
                      "eastus2", "en-US-AriaNeural", "en-US", "cheerful", "", "+5%", "", ""]),
                  patch.object(server_setup, "optional_float", return_value=1.2),
                  patch.object(server_setup, "configure_api_auth",
                               return_value={"key_env": "AZURE_SPEECH_KEY"})):
                server_setup.configure_tts("default", sets_dir, sets_dir)

            config = json.loads((voice_set / "settings.json").read_text())
            speech = config["speech"]
            self.assertEqual(speech["engine"], "azure-speech")
            self.assertEqual(speech["region"], "eastus2")
            self.assertEqual(speech["style_degree"], 1.2)
            self.assertEqual(speech["rate"], "+5%")


if __name__ == "__main__":
    unittest.main()
