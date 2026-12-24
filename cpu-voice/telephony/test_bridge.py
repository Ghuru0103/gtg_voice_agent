"""Protocol and loopback mock tests; these never place a telephone call."""
import asyncio
import base64
import email.policy
import io
import json
import struct
import threading
import unittest
import uuid
import wave
from email.parser import BytesParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from bridge import (Settings, TurnDetector, VoiceBridge, ProtocolError,
                    packet, read_packet, reply_pcm, resample_8_to_16, wav_bytes)

LOUD = struct.pack("<160h", *([1000, -1000] * 80))
QUIET = bytes(320)


class AudioTests(unittest.TestCase):
    def test_resample(self):
        self.assertEqual(struct.unpack("<6h", resample_8_to_16(struct.pack("<3h", 10, 20, 30))),
                         (10, 15, 20, 25, 30, 30))
        self.assertEqual(struct.unpack("<2h", reply_pcm(wav_bytes(struct.pack("<6h", 3, 6, 9, 2, 5, 8), 24000))),
                         (6, 5))

    def test_bad_wav(self):
        with self.assertRaises((ValueError, RuntimeError, wave.Error, EOFError)):
            reply_pcm(wav_bytes(QUIET, 16000))

    def test_silence_and_short_noise(self):
        detector = TurnDetector(Settings("test", silence_ms=80))
        self.assertIsNone(detector.feed(QUIET * 25))
        self.assertIsNone(detector.feed(LOUD * 2 + QUIET * 5))
        self.assertIsNone(detector.feed(LOUD * 5))
        data = detector.feed(QUIET * 4)
        self.assertIsNotNone(data)
        self.assertGreaterEqual(len(data), 9 * 320)

    def test_maximum_turn(self):
        detector = TurnDetector(Settings("test", max_turn_s=1))
        self.assertEqual(len(detector.feed(LOUD * 50)), 16000)

    def test_invalid_settings(self):
        with self.assertRaises(ValueError):
            Settings("")
        with self.assertRaises(ValueError):
            Settings("abc", energy=0)


class ProtocolTests(unittest.IsolatedAsyncioTestCase):
    async def test_fragmented_frame(self):
        reader = asyncio.StreamReader()
        reader.feed_data(packet(0x10, LOUD)[:2])
        read = asyncio.create_task(read_packet(reader))
        await asyncio.sleep(0)
        reader.feed_data(packet(0x10, LOUD)[2:])
        self.assertEqual(await read, (0x10, LOUD))

    async def test_odd_pcm_and_unknown(self):
        for invalid in (packet(0x10, b"x"), packet(0x11, QUIET), packet(1, b"x")):
            reader = asyncio.StreamReader()
            reader.feed_data(invalid)
            with self.assertRaises(ProtocolError):
                await read_packet(reader)


class MockHandler(BaseHTTPRequestHandler):
    def do_POST(self):
        raw = self.rfile.read(int(self.headers["Content-Length"]))
        msg = BytesParser(policy=email.policy.default).parsebytes(
            ("Content-Type: " + self.headers["Content-Type"] + "\r\n\r\n").encode() + raw)
        fields = {item.get_param("name", header="content-disposition"): item.get_payload(decode=True)
                  for item in msg.iter_parts()}
        self.server.received.append((self.path, self.headers.get("Authorization"), fields))
        if self.server.fail:
            self.send_error(503)
            return
        out = wav_bytes(struct.pack("<960h", *([400] * 960)), 24000)
        payload = json.dumps({"transcript": "test", "reply": "test",
                              "audio_b64": base64.b64encode(out).decode()}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *args):
        pass


class BridgeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.http = ThreadingHTTPServer(("127.0.0.1", 0), MockHandler)
        self.http.received = []
        self.http.fail = False
        self.thread = threading.Thread(target=self.http.serve_forever, daemon=True)
        self.thread.start()
        self.bridge = VoiceBridge(Settings("test-token", api_port=self.http.server_port,
                                            silence_ms=80, idle_s=5))
        self.tcp = await asyncio.start_server(self.bridge.handle, "127.0.0.1", 0)
        self.address = self.tcp.sockets[0].getsockname()
        self.writers = []

    async def asyncTearDown(self):
        for writer in self.writers:
            writer.close()
            await writer.wait_closed()
        self.tcp.close()
        await self.tcp.wait_closed()
        for _ in range(100):
            if not self.bridge.active:
                break
            await asyncio.sleep(.01)
        await asyncio.to_thread(self.http.shutdown)
        self.http.server_close()
        self.thread.join()

    async def connect(self):
        reader, writer = await asyncio.open_connection(*self.address)
        self.writers.append(writer)
        return reader, writer

    async def send_turn(self, writer, session):
        writer.write(packet(1, session.bytes))
        for frame in [LOUD] * 5 + [QUIET] * 4:
            writer.write(packet(0x10, frame))
        await writer.drain()

    async def test_loopback_turn(self):
        reader, writer = await self.connect()
        session = uuid.uuid4()
        await self.send_turn(writer, session)
        a = await asyncio.wait_for(read_packet(reader), 3)
        b = await asyncio.wait_for(read_packet(reader), 3)
        self.assertEqual(a, (0x10, struct.pack("<160h", *([400] * 160))))
        self.assertEqual(b, a)
        path, auth, fields = self.http.received[0]
        self.assertEqual(path, "/api/voice")
        self.assertEqual(auth, "Bearer test-token")
        self.assertEqual(fields["session_id"], str(session).encode())
        self.assertEqual(fields["language"], b"ta")
        with wave.open(io.BytesIO(fields["audio"]), "rb") as wav:
            self.assertEqual((wav.getframerate(), wav.getsampwidth(), wav.getnchannels()),
                             (16000, 2, 1))
            self.assertEqual(wav.getnframes(), 9 * 160 * 2)
        writer.write(packet(0))
        await writer.drain()
        self.assertEqual(await asyncio.wait_for(reader.read(), 2), b"")

    async def test_http_failure_closes_channel(self):
        reader, writer = await self.connect()
        self.http.fail = True
        await self.send_turn(writer, uuid.uuid4())
        self.assertEqual(await asyncio.wait_for(reader.read(), 3), b"")
        self.assertEqual(len(self.http.received), 1)

    async def test_busy_and_dtmf_escape(self):
        reader, writer = await self.connect()
        writer.write(packet(1, uuid.uuid4().bytes))
        await writer.drain()
        for _ in range(50):
            if self.bridge.active:
                break
            await asyncio.sleep(.01)
        other_reader, other_writer = await self.connect()
        self.assertEqual(await asyncio.wait_for(other_reader.read(), 2), b"")
        writer.write(packet(3, b"*"))
        await writer.drain()
        self.assertEqual(await asyncio.wait_for(reader.read(), 2), b"")
        self.assertEqual(self.http.received, [])


if __name__ == "__main__":
    unittest.main()

