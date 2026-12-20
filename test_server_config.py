import json
import asyncio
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

    def test_invalid_saved_sessions_are_rejected(self):
        import pickle
        self.cloud.write_bytes(pickle.dumps({"user_data": {"uid": 1}}))
        with self.assertRaises(ValueError):
            server_config.load_cloud_session()
        self.local.write_bytes(pickle.dumps({"user_data": None}))
        with self.assertRaises(ValueError):
            server_config.load_local_session()

    @unittest.skipIf(server_config.os.name == "nt", "lock contention test uses POSIX flock")
    def test_playback_lock_creates_private_lock_file_and_serializes_waiters(self):
        async def exercise():
            first_entered = asyncio.Event()
            second_entered = asyncio.Event()

            async def first():
                async with server_config.playback_lock():
                    first_entered.set()
                    await asyncio.sleep(0.05)

            async def second():
                async with server_config.playback_lock():
                    second_entered.set()

            first_task = asyncio.create_task(first())
            await first_entered.wait()
            second_task = asyncio.create_task(second())
            await asyncio.sleep(0.02)
            self.assertFalse(second_entered.is_set())
            await first_task
            await second_task
            self.assertTrue(second_entered.is_set())

        asyncio.run(exercise())
        lock_path = self.root / "playback.lock"
        self.assertTrue(lock_path.is_file())
        self.assertEqual(lock_path.stat().st_mode & 0o777, 0o600)


if __name__ == "__main__":
    unittest.main()
