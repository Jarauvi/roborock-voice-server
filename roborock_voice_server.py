"""Local controls for a Roborock robot."""
import argparse
import asyncio
import base64
from contextlib import asynccontextmanager
import hashlib
import json
import secrets
from pathlib import Path
import ssl
import subprocess
import sys
import time
import urllib.request
import wave

import aiomqtt
from Crypto.Cipher import AES, PKCS1_v1_5
from Crypto.PublicKey import RSA
from Crypto.Util.Padding import pad
from roborock.devices.transport.mqtt_channel import create_mqtt_encoder, create_mqtt_decoder
from roborock.exceptions import RoborockException
from roborock.protocol import create_mqtt_params
from roborock.protocols.v1_protocol import (
    RequestMessage,
    create_map_response_decoder,
    create_security_data,
    decode_rpc_response,
)
from roborock.roborock_message import RoborockMessageProtocol as Protocol
import server_config

EN_URL = "https://awsde0.fds.api.xiaomi.com/tanosv/app/voice-pkg/package/tanosv_en_v6.pkg"
EN_SHA256 = "5d6dd63171d0bcbb6ad30683a2dd95f3c9e24dbafb1c371e1d48731ca76db930"


def stock_params():
    with urllib.request.urlopen(EN_URL, timeout=15) as response:
        data = response.read(1810917)
        if hashlib.sha256(data).hexdigest() != EN_SHA256:
            raise ValueError("Unexpected Xiaomi package, aborting")
        md5 = hashlib.md5(data).hexdigest()
        if response.headers.get("content-md5") != md5:
            raise ValueError("Xiaomi checksum mismatch")
    return {"url": EN_URL, "md5": md5, "sid": 3}


# The V1 message length field is a 2-byte big-endian int, so the whole encoded
# play_audio request must stay below 64 KiB. The RSA-wrapped key adds 256 bytes
# and base64 inflates the audio by 4/3, leaving roughly 48 KiB for raw Ogg.
MAX_OGG_BYTES = 45000


def _encode_once(wav, quality, sample_rate):
    import imageio_ffmpeg

    # The app records up to ten seconds by default. Keep long error prompts
    # intact by slightly increasing tempo only when necessary.
    with wave.open(str(wav), "rb") as source:
        seconds = source.getnframes() / source.getframerate()
    filters = ["-af", f"atempo={seconds / 9.8:.6f}"] if seconds > 10 else []
    if sample_rate not in (8000, 16000, 24000):
        raise ValueError("Sample rate must be 8000, 16000, or 24000 Hz")
    return subprocess.check_output([
        imageio_ffmpeg.get_ffmpeg_exe(), "-nostdin", "-v", "error", "-i", str(wav),
        "-map", "0:a:0", *filters, "-ac", "1", "-ar", str(sample_rate), "-c:a", "libvorbis",
        "-q:a", str(quality), "-f", "ogg", "pipe:1",
    ])


def encode_clip(wav, quality=8, sample_rate=16000):
    """Encode to Ogg Vorbis, degrading quality/rate until the V1 message fits."""
    candidates = [(sample_rate, quality)]
    for rate in (16000, 8000):
        for q in (8, 6, 4, 2):
            if (rate, q) not in candidates:
                candidates.append((rate, q))
    for rate, q in candidates:
        audio = _encode_once(wav, q, rate)
        if len(audio) <= MAX_OGG_BYTES:
            return audio
    raise ValueError(f"Clip {wav} does not fit the 64 KiB voice-message limit even at 8 kHz/q2")


def playback_params(audio, public_key):
    """Encrypt an Ogg voice message for the V1 play_audio API."""
    key = secrets.token_bytes(16)
    iv = secrets.token_bytes(16)
    recipient = RSA.construct((int(public_key["n"], 16), int(public_key["e"], 16)))
    header = PKCS1_v1_5.new(recipient).encrypt(iv + key)
    body = AES.new(key, AES.MODE_CBC, iv).encrypt(pad(audio, AES.block_size))
    return {"security": {"cipher_suite": 1},
            "audio": base64.b64encode(header + body).decode("ascii")}


async def prepare_message(rpc, audio):
    result = await rpc("get_random_pkey")
    if not isinstance(result, dict) or not isinstance(result.get("pub_key"), dict):
        raise ValueError("Device did not provide its public key")
    return playback_params(audio, result["pub_key"])


async def play(rpc, audio):
    return await rpc("play_audio", await prepare_message(rpc, audio))


def clip_seconds(audio):
    # The final Vorbis page records the sample count after any tempo adjustment.
    page = audio.rindex(b"OggS")
    vorbis = audio.index(b"\x01vorbis")
    sample_rate = int.from_bytes(audio[vorbis + 12:vorbis + 16], "little")
    if sample_rate not in (8000, 16000, 24000):
        raise ValueError(f"Unexpected Vorbis sample rate {sample_rate}")
    seconds = int.from_bytes(audio[page + 6:page + 14], "little") / sample_rate
    if not 0 < seconds <= 10.1:
        raise ValueError("Unexpected voice message duration")
    return seconds


async def volume(rpc, level):
    await rpc("change_sound_volume", [level])
    actual = await rpc("get_sound_volume")
    print(time.strftime("%H:%M:%S"), "Volume", actual, flush=True)
    if actual != level:
        raise ValueError(f"Expected volume {level}, got {actual}")


@asynccontextmanager
async def muted_session(rpc):
    original = await rpc("get_sound_volume")
    if type(original) is not int or not 0 <= original <= 100:
        raise ValueError("Cannot determine original volume")
    print("Original volume", original, flush=True)
    try:
        await volume(rpc, 0)
        yield
    finally:
        try:
            await volume(rpc, original)
        except (aiomqtt.MqttError, OSError, RoborockException, ValueError):
            print("Reconnecting to restore volume", original, flush=True)
            async with connect() as (fresh, _):
                await volume(fresh, original)


async def play_boosted(rpc, audio, *, expected=None, positioning=False, volume_level=100):
    if isinstance(volume_level, bool) or not isinstance(volume_level, int) or not 0 <= volume_level <= 100:
        raise ValueError("playback volume must be an integer from 0 to 100")
    duration = clip_seconds(audio)
    params = await prepare_message(rpc, audio)
    latest = await rpc("get_status")
    if latest.get("dnd_enabled") != 0:
        return "Skipped during quiet hours"
    if expected is not None:
        if any(latest.get(k) != expected.get(k) for k in ("state", "error_code")):
            return "Skipped outdated prompt"
        if positioning and latest.get("is_locating") != 1:
            return "Skipped completed positioning"
        if not positioning and latest.get("is_locating") and not latest.get("error_code"):
            return "Skipped while positioning"
    try:
        await volume(rpc, volume_level)
        reply = await rpc("play_audio", params)
        print(f"Playback reply {reply}, clip length {duration:.2f}s", flush=True)
        await asyncio.sleep(duration + 0.35)
        return reply
    finally:
        await volume(rpc, 0)


async def trial(rpc, audio):
    status = await rpc("get_status")
    if (status.get("state") not in (3, 8, 10, 100) or status.get("error_code") != 0
            or status.get("dnd_enabled") != 0):
        raise ValueError("Robot busy, quiet hours active, or reporting an error")
    async with muted_session(rpc):
        print("Testing the stock voice while muted", await rpc("test_sound_volume"), flush=True)
        await asyncio.sleep(4)
        await play_boosted(rpc, audio)
        await asyncio.sleep(2)


def matching_reply(msg, request_id, on_error=None):
    """The V1 response channel also carries unsolicited device status updates."""
    if msg.protocol != Protocol.RPC_RESPONSE or not msg.payload:
        return None
    try:
        payload = json.loads(msg.payload)
    except (ValueError, TypeError):
        return None
    dps = payload.get("dps") if isinstance(payload, dict) else None
    if not isinstance(dps, dict):
        return None
    if on_error and "120" in dps:
        code = dps["120"]
        if isinstance(code, str) and code.isdecimal():
            code = int(code)
        if type(code) is int:
            on_error(code)
    if "102" not in dps:
        return None
    reply = decode_rpc_response(msg)
    return reply if reply.request_id == request_id else None


def matching_map_reply(msg, request_id, decoder):
    """Decode the separate V1 map stream and return its matching response bytes."""
    if msg.protocol not in (Protocol.MAP_RESPONSE_PART, Protocol.MAP_RESPONSE):
        return None
    response = decoder(msg)
    if response is not None and response.request_id == request_id:
        return response.data
    return None


@asynccontextmanager
async def connect(*, on_error=None):
    settings = server_config.load()
    if settings["transport"] == "local-server":
        user_data = server_config.load_local_session()
    else:
        user_data, _ = server_config.load_cloud_session()
    credentials = server_config.load_robot_credentials()
    mp = create_mqtt_params(user_data.rriot)
    encode = create_mqtt_encoder(credentials["local_key"])
    decode = create_mqtt_decoder(credentials["local_key"])
    security = create_security_data(user_data.rriot)
    suffix = f"{user_data.rriot.u}/{mp.username}/{credentials['duid']}"
    async with aiomqtt.Client(mp.host, port=mp.port, username=mp.username,
                              password=mp.password, tls_context=ssl.create_default_context()) as client:
        await client.subscribe("rr/m/o/" + suffix)

        # Multiple clients share the response topic. The library's default
        # counter starts at the same value in every Python process.
        next_id = 10000 + secrets.randbelow(22767)

        async def rpc(method, params=None):
            nonlocal next_id
            request = RequestMessage(method=method, params=params, request_id=next_id)
            request_id = next_id
            next_id = 10000 if next_id == 32766 else next_id + 1
            map_decoder = create_map_response_decoder(security) if method == "get_map_v1" else None
            message = request.encode_message(Protocol.RPC_REQUEST, security_data=security)
            await client.publish("rr/m/i/" + suffix, encode(message))
            async with asyncio.timeout(20):
                async for packet in client.messages:
                    batch = decode(packet.payload)
                    for msg in batch if isinstance(batch, list) else [batch]:
                        if map_decoder is not None:
                            map_data = matching_map_reply(msg, request_id, map_decoder)
                            if map_data is not None:
                                return map_data
                        reply = matching_reply(msg, request.request_id, on_error)
                        if reply is None:
                            continue
                        if reply.api_error:
                            raise RoborockException(f"{method} failed {reply.api_error}") from reply.api_error
                        data = reply.data
                        if method == "get_map_v1":
                            # The RPC reply is only an acknowledgement. The
                            # encrypted map arrives separately as protocols 300/301.
                            if isinstance(data, bytes):
                                return data
                            continue
                        if isinstance(data, list) and len(data) == 1:
                            data = data[0]
                        if method == "get_status" and (not isinstance(data, dict) or "state" not in data):
                            continue
                        if method == "get_sound_volume" and type(data) is not int:
                            continue
                        return data
            raise ConnectionError("MQTT stream ended")

        yield rpc, security


async def run(args):
    if args.command == "encode":
        args.output.write_bytes(encode_clip(args.wav))
        return
    if args.command == "english":
        params = stock_params()
    if args.command in ("speak", "trial"):
        audio = encode_clip(args.wav)
    async with connect() as (rpc, _):
        before = await rpc("get_current_sound")
        progress = await rpc("get_sound_progress")
        print("Current", before, "Last result", progress, flush=True)
        if args.command == "trial":
            if progress.get("state") in (1, 2):
                raise ValueError("Sound installation in progress")
            return await trial(rpc, audio)
        if args.command == "status":
            return
        status = await rpc("get_status")
        if (status.get("state") != 8 or status.get("error_code") != 0
                or status.get("dnd_enabled") != 0 or progress.get("state") in (1, 2)):
            raise ValueError("Robot busy, quiet hours active, or not charging")
        if args.command == "speak":
            print("Playback reply", await play(rpc, audio))
            return
        if before.get("language") != "en":
            raise ValueError("Expected the English voice to be active")
        if before.get("sid_in_use") == params["sid"]:
            sys.exit("English sid 3 already active. Skipping reinstall.")
        print("Install reply", await rpc("dnld_install_sound", params), flush=True)
        changed = False
        for _ in range(60):
            await asyncio.sleep(1)
            current = await rpc("get_sound_progress")
            if current != progress:
                changed = True
                print(current, flush=True)
                progress = current
                if current.get("state") in (3, 4):
                    break
        after = await rpc("get_current_sound")
        print("After", after)
        if not changed or progress.get("state") != 3 or after.get("sid_in_use") != params["sid"]:
            sys.exit("English installation unconfirmed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("status")
    commands.add_parser("english", help="Install Xiaomi's S6 MaxV English pack")
    commands.add_parser("speak", help="Play a Finnish WAV through the robot while docked").add_argument("wav", type=Path)
    commands.add_parser("trial", help="Test muted stock voice and boosted Finnish playback, then restore volume").add_argument("wav", type=Path)
    encode = commands.add_parser("encode", help="Convert one WAV offline")
    encode.add_argument("wav", type=Path)
    encode.add_argument("output", type=Path)
    try:
        asyncio.run(asyncio.wait_for(run(parser.parse_args()), 120))
    except (RoborockException, ValueError, TimeoutError, aiomqtt.MqttError) as exc:
        sys.exit(f"{type(exc).__name__} {exc}")
