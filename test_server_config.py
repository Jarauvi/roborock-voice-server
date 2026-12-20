import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import server_config


class ServerConfigTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.config = self.root / "voice-server.json"
        self.cloud = self.root / "official-cloud-session.pkl"
        self.local = self.root / "local-server-session.pkl"
        self.creds = self.root / "robot-credentials.json"
        self.patchers = [
            patch.object(server_config, "DATA_DIR", self.root),
            patch.object(server_config, "CONFIG_PATH", self.config),
            patch.object(server_config, "CLOUD_SESSION_PATH", self.cloud),
            patch.object(server_config, "LOCAL_SESSION_PATH", self.local),
            patch.object(server_config, "ROBOT_CREDENTIALS_PATH", self.creds),
        ]
        for item in self.patchers:
            item.start()
            self.addCleanup(item.stop)

    def tearDown(self):
        self.temp.cleanup()

    def test_defaults_and_validated_save(self):
        self.assertEqual(server_config.load(), server_config.DEFAULTS)
        server_config.save({"transport": "roborock-cloud", "announcement_volume": 42})
        self.assertEqual(server_config.load(), {
            "transport": "roborock-cloud", "announcement_volume": 42})
        self.assertEqual(self.config.stat().st_mode & 0o777, 0o600)

    def test_rejects_bad_config_values(self):
        for value in ({"transport": "unknown"}, {"announcement_volume": True},
                      {"announcement_volume": 101}):
            with self.subTest(value=value), self.assertRaises(ValueError):
                server_config.save(value)
        self.config.write_text("[]")
        with self.assertRaises(ValueError):
            server_config.load()

    def test_device_credentials_round_trip_and_validation(self):
        server_config.save_robot_credentials(" local-key ", " robot-id ")
        self.assertEqual(server_config.load_robot_credentials(), {
            "local_key": "local-key", "duid": "robot-id"})
        self.assertEqual(self.creds.stat().st_mode & 0o777, 0o600)
        with self.assertRaises(ValueError):
            server_config.save_robot_credentials("", "robot-id")
        self.creds.write_text(json.dumps({"local_key": " ", "duid": "id"}))
        with self.assertRaises(ValueError):
            server_config.load_robot_credentials()

    def test_session_round_trips_and_missing_session_guidance(self):
        with self.assertRaisesRegex(RuntimeError, "official cloud login"):
            server_config.load_cloud_session()
        with self.assertRaisesRegex(RuntimeError, "local-server login"):
            server_config.load_local_session()
        server_config.save_cloud_session({"uid": 5}, "https://example.test")
        server_config.save_local_session({"uid": 6})
        self.assertEqual(server_config.load_cloud_session(),
                         ({"uid": 5}, "https://example.test"))
        self.assertEqual(server_config.load_local_session(), {"uid": 6})


if __name__ == "__main__":
    unittest.main()
