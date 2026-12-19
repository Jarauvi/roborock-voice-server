"""Private connection and playback settings shared by the service and CLI."""
import asyncio
from contextlib import asynccontextmanager
import errno
import json
import os
import pickle
from pathlib import Path
import runtime_paths

DATA_DIR = runtime_paths.DATA_DIR
CONFIG_PATH = DATA_DIR / "voice-server.json"
CLOUD_SESSION_PATH = DATA_DIR / "official-cloud-session.pkl"
DEFAULTS = {"transport": "local-server", "announcement_volume": 100}


@asynccontextmanager
async def playback_lock():
    """Serialize announcements across the API and monitor service processes."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    lock_path = DATA_DIR / "playback.lock"
    fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
    if os.fstat(fd).st_size == 0:
        os.write(fd, b"\0")
    acquired = False
    try:
        while not acquired:
            try:
                if os.name == "nt":
                    import msvcrt
                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                acquired = True
            except BlockingIOError:
                await asyncio.sleep(0.1)
            except OSError as exc:
                if exc.errno not in (errno.EACCES, errno.EDEADLK, errno.EAGAIN):
                    raise
                await asyncio.sleep(0.1)
        yield
    finally:
        if acquired:
            if os.name == "nt":
                import msvcrt
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def load() -> dict:
    try:
        value = json.loads(CONFIG_PATH.read_text())
    except FileNotFoundError:
        value = {}
    if not isinstance(value, dict):
        raise ValueError(f"{CONFIG_PATH} must contain a JSON object")
    config = {**DEFAULTS, **value}
    if config["transport"] not in {"local-server", "roborock-cloud"}:
        raise ValueError("transport must be local-server or roborock-cloud")
    level = config["announcement_volume"]
    if isinstance(level, bool) or not isinstance(level, int) or not 0 <= level <= 100:
        raise ValueError("announcement_volume must be an integer from 0 to 100")
    return config


def save(config: dict) -> None:
    merged = {**DEFAULTS, **config}
    if merged["transport"] not in {"local-server", "roborock-cloud"}:
        raise ValueError("transport must be local-server or roborock-cloud")
    level = merged["announcement_volume"]
    if isinstance(level, bool) or not isinstance(level, int) or not 0 <= level <= 100:
        raise ValueError("announcement_volume must be an integer from 0 to 100")
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    temp = CONFIG_PATH.with_suffix(".json.tmp")
    temp.write_text(json.dumps(merged, indent=2) + "\n")
    temp.chmod(0o600)
    temp.replace(CONFIG_PATH)


def save_cloud_session(user_data, base_url: str) -> None:
    """Persist Roborock's cloud user session for noninteractive monitor starts."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    temp = CLOUD_SESSION_PATH.with_suffix(".pkl.tmp")
    with temp.open("wb") as handle:
        os.chmod(temp, 0o600)
        pickle.dump({"user_data": user_data, "base_url": base_url}, handle)
    temp.replace(CLOUD_SESSION_PATH)


def load_cloud_session():
    try:
        with CLOUD_SESSION_PATH.open("rb") as handle:
            value = pickle.load(handle)
    except FileNotFoundError as exc:
        raise RuntimeError(
            "official cloud login is not initialized; run server_setup.py and choose Cloud login"
        ) from exc
    if not isinstance(value, dict) or not value.get("user_data") or not value.get("base_url"):
        raise ValueError(f"invalid official cloud session in {CLOUD_SESSION_PATH}")
    return value["user_data"], value["base_url"]
