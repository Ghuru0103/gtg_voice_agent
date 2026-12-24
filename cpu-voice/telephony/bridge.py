"""Optional, local AudioSocket-to-voice-API bridge. No outbound dial capability."""
from __future__ import annotations

import argparse
import asyncio
import base64
import binascii
import collections
import http.client
import io
import json
import logging
import math
import os
import struct
import uuid
import wave
from dataclasses import dataclass

LOG = logging.getLogger("audiosocket")
RATE = 8000
FRAME_BYTES = 320  # 20 ms, mono int16
MAX_AUDIO_BYTES = RATE * 2 * 45
MAX_RESPONSE_BYTES = 4_000_000


class ProtocolError(ValueError):
    pass


class VoiceError(RuntimeError):
    pass


def packet(kind: int, payload: bytes = b"") -> bytes:
    if len(payload) > 65535:
        raise ProtocolError("Oversize packet")
    return struct.pack("!BH", kind, len(payload)) + payload


async def read_packet(reader: asyncio.StreamReader) -> tuple[int, bytes]:
    kind, length = struct.unpack("!BH", await reader.readexactly(3))
    if kind == 0 and length:
        raise ProtocolError("Invalid hangup packet")
    if kind == 1 and length != 16:
        raise ProtocolError("Invalid UUID packet")
    if kind == 3 and length != 1:
        raise ProtocolError("Invalid DTMF packet")
    if kind == 0x10 and (length == 0 or length % 2 or length > 16000):
        raise ProtocolError("Invalid 8k PCM packet")
    if kind not in (0, 1, 3, 0x10, 0xFF):
        raise ProtocolError("Unsupported packet type; only 8k AudioSocket supported")
    return kind, await reader.readexactly(length)


def samples(pcm: bytes) -> tuple[int, ...]:
    if len(pcm) % 2:
        raise ProtocolError("Odd PCM length")
    return struct.unpack("<" + "h" * (len(pcm) // 2), pcm)


def resample_8_to_16(pcm: bytes) -> bytes:
    source = samples(pcm)
    if not source:
        return b""
    result = []
    for i, sample in enumerate(source):
        result.extend((sample, (sample + source[min(i + 1, len(source) - 1)]) // 2))
    return struct.pack("<" + "h" * len(result), *result)


def wav_bytes(pcm: bytes, rate: int) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(pcm)
    return out.getvalue()


def reply_pcm(wav_data: bytes) -> bytes:
    """Downsample the API's 24k int16 PCM to 8k with a short low-pass average."""
    with wave.open(io.BytesIO(wav_data), "rb") as wav:
        if (wav.getnchannels(), wav.getsampwidth(), wav.getframerate()) != (1, 2, 24000):
            raise VoiceError("Unsupported API reply WAV")
        if wav.getnframes() > 24_000 * 45:
            raise VoiceError("Reply duration exceeds limit")
        pcm = wav.readframes(wav.getnframes())
        if len(pcm) != 2 * wav.getnframes():
            raise VoiceError("Truncated reply WAV")
    source = samples(pcm)
    output = [sum(source[i:i + 3]) // len(source[i:i + 3]) for i in range(0, len(source), 3)]
    return struct.pack("<" + "h" * len(output), *output)


@dataclass(frozen=True)
class Settings:
    token: str
    api_port: int = 8765
    port: int = 9019
    language: str = "ta"
    energy: int = 450
    silence_ms: int = 700
    max_turn_s: int = 15
    idle_s: int = 30
    max_call_s: int = 300
    api_timeout_s: int = 60

    def __post_init__(self) -> None:
        if not self.token or "\r" in self.token or "\n" in self.token:
            raise ValueError("VOICE_AGENT_TOKEN is required")
        if self.language not in ("ta", "en", "auto"):
            raise ValueError("Unsupported language")
        if not (1 <= self.api_port <= 65535 and 1 <= self.port <= 65535):
            raise ValueError("Invalid port")
        if not (1 <= self.energy <= 32767 and 20 <= self.silence_ms <= 3000):
            raise ValueError("Invalid VAD settings")
        if not (1 <= self.max_turn_s <= 30 and 1 <= self.idle_s <= 120 and
                1 <= self.max_call_s <= 900 and 1 <= self.api_timeout_s <= 120):
            raise ValueError("Invalid duration")


class TurnDetector:
    """Simple energy-gated utterance collector; preserve 200ms preceding onset."""
    def __init__(self, settings: Settings):
        self.settings = settings
        self.pending = bytearray()
        self.pre_roll: collections.deque[bytes] = collections.deque(maxlen=10)
        self.current = bytearray()
        self.silent_ms = 0
        self.voiced_ms = 0

    def reset(self) -> None:
        self.pending.clear()
        self.pre_roll.clear()
        self.current.clear()
        self.silent_ms = self.voiced_ms = 0

    def finish(self) -> bytes | None:
        data = None
        if self.voiced_ms >= 100:
            # Retain speech end; trim excess end silence to at most 200ms.
            trim = max(0, self.silent_ms - 200) * RATE * 2 // 1000
            data = bytes(self.current[:-trim] if trim else self.current)
        self.reset()
        return data

    def feed(self, pcm: bytes) -> bytes | None:
        self.pending.extend(pcm)
        while len(self.pending) >= FRAME_BYTES:
            frame = bytes(self.pending[:FRAME_BYTES])
            del self.pending[:FRAME_BYTES]
            values = samples(frame)
            rms = math.sqrt(sum(v*v for v in values) / len(values))
            active = rms >= self.settings.energy
            if not self.current and not active:
                self.pre_roll.append(frame)
                continue
            if not self.current:
                self.current.extend(b"".join(self.pre_roll))
                self.pre_roll.clear()
            self.current.extend(frame)
            if active:
                self.voiced_ms += 20
                self.silent_ms = 0
            else:
                self.silent_ms += 20
            if (self.silent_ms >= self.settings.silence_ms or
                    len(self.current) >= self.settings.max_turn_s * RATE * 2):
                return self.finish()
        return None


def request_reply(settings: Settings, session_id: str, pcm8: bytes) -> bytes:
    """Synchronous HTTP operation on a worker thread, only to loopback."""
    audio = wav_bytes(resample_8_to_16(pcm8), 16000)
    boundary = "VOICE-" + uuid.uuid4().hex
    def field(name: str, value: str) -> bytes:
        return f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode()
    body = (
        field("session_id", session_id) + field("language", settings.language) + field("channel", "telephone") +
        f'--{boundary}\r\nContent-Disposition: form-data; name="audio"; filename="turn.wav"\r\nContent-Type: audio/wav\r\n\r\n'.encode() +
        audio + f"\r\n--{boundary}--\r\n".encode()
    )
    conn = http.client.HTTPConnection("127.0.0.1", settings.api_port, timeout=settings.api_timeout_s)
    try:
        conn.request("POST", "/api/voice", body=body, headers={
            "Authorization": "Bearer " + settings.token,
            "Content-Type": "multipart/form-data; boundary=" + boundary,
            "Accept": "application/json",
        })
        response = conn.getresponse()
        if response.status != 200:
            raise VoiceError(f"Voice API returned HTTP {response.status}")
        if response.getheader("Content-Type", "").split(";")[0].strip() != "application/json":
            raise VoiceError("Expected JSON from voice API")
        payload = response.read(MAX_RESPONSE_BYTES + 1)
        if len(payload) > MAX_RESPONSE_BYTES:
            raise VoiceError("Voice API reply too large")
        data = json.loads(payload)
        if not isinstance(data, dict) or not isinstance(data.get("reply"), str):
            raise VoiceError("Invalid voice API response")
        encoded = data.get("audio_b64")
        if not isinstance(encoded, str) or not encoded:
            raise VoiceError("Voice API returned no playable audio")
        return reply_pcm(base64.b64decode(encoded, validate=True))
    except (OSError, http.client.HTTPException, ValueError, wave.Error,
            EOFError, binascii.Error) as exc:
        raise VoiceError("Voice API unavailable or malformed response") from exc
    finally:
        conn.close()


class VoiceBridge:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.active = False

    async def playback(self, writer: asyncio.StreamWriter, pcm: bytes) -> None:
        loop = asyncio.get_running_loop()
        due = loop.time()
        for offset in range(0, len(pcm), FRAME_BYTES):
            if writer.is_closing():
                return
            chunk = pcm[offset:offset + FRAME_BYTES].ljust(FRAME_BYTES, b"\0")
            writer.write(packet(0x10, chunk))
            await asyncio.wait_for(writer.drain(), timeout=2)
            due += 0.02
            await asyncio.sleep(max(0, due - loop.time()))

    async def turn(self, writer: asyncio.StreamWriter, session: str, pcm: bytes) -> None:
        try:
            reply = await asyncio.to_thread(request_reply, self.settings, session, pcm)
            if not reply:
                raise VoiceError("Empty reply audio")
            await self.playback(writer, reply)
        except (VoiceError, OSError, TimeoutError):
            # Do not silently leave the caller stranded or invent a reply.
            LOG.warning("Voice turn unavailable; ending bridge")
            writer.close()

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        if self.active:
            LOG.info("Bridge busy; rejected concurrent channel")
            writer.close()
            await writer.wait_closed()
            return
        self.active = True
        turn: asyncio.Task | None = None
        try:
            kind, start = await asyncio.wait_for(read_packet(reader), timeout=5)
            if kind != 1:
                raise ProtocolError("First packet must identify session UUID")
            session = str(uuid.UUID(bytes=start))
            detector = TurnDetector(self.settings)
            loop = asyncio.get_running_loop()
            deadline = loop.time() + self.settings.max_call_s
            while loop.time() < deadline and not writer.is_closing():
                try:
                    timeout = min(self.settings.idle_s, deadline - loop.time())
                    kind, pcm = await asyncio.wait_for(read_packet(reader), timeout=timeout)
                except asyncio.TimeoutError:
                    # Idle/absolute deadline ends the connection; never retry calls.
                    break
                if kind in (0, 0xFF):
                    break
                if kind == 1:
                    raise ProtocolError("Unexpected repeated UUID")
                if kind == 3 and pcm == b"*":
                    break  # caller escape
                if turn and turn.done():
                    await turn
                    turn = None
                    detector.reset()
                if turn:
                    continue  # half-duplex; ignore echo and caller audio while thinking/playing
                if kind == 0x10:
                    utterance = detector.feed(pcm)
                elif kind == 3 and pcm == b"#":
                    utterance = detector.finish()
                else:
                    continue
                if utterance and len(utterance) <= MAX_AUDIO_BYTES:
                    turn = asyncio.create_task(self.turn(writer, session, utterance))
        except (ProtocolError, asyncio.IncompleteReadError, TimeoutError, OSError):
            LOG.info("Channel disconnected or invalid")
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except OSError:
                pass
            try:
                # Keep the one-call slot until the outstanding bounded API request ends.
                # This lets local inference finish safely without starting a second turn.
                if turn:
                    await turn
            finally:
                self.active = False

    async def serve(self) -> None:
        server = await asyncio.start_server(self.handle, "127.0.0.1", self.settings.port,
                                            limit=65536, backlog=4)
        LOG.info("AudioSocket bridge ready on loopback port %s", self.settings.port)
        async with server:
            await server.serve_forever()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=9019)
    parser.add_argument("--api-port", type=int, default=8765)
    parser.add_argument("--language", choices=("ta", "en", "auto"), default="ta")
    parser.add_argument("--energy", type=int, default=450)
    parser.add_argument("--silence-ms", type=int, default=700)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    settings = Settings(token=os.getenv("VOICE_AGENT_TOKEN", ""), **vars(args))
    try:
        asyncio.run(VoiceBridge(settings).serve())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()

