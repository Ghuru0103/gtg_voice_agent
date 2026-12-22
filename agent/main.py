"""One explicitly started, local-only GTG Voice conversation."""
import asyncio
import io
import json
import os
import re
import ssl
import subprocess
import sys
import wave
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

import numpy as np
from faster_whisper import WhisperModel
from loguru import logger
from pipecat.audio.vad.silero import SileroVADAnalyzer
from pipecat.audio.vad.vad_analyzer import VADState
from pipecat.frames.frames import DataFrame, OutputAudioRawFrame
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.worker import PipelineWorker
from pipecat.processors.frame_processor import FrameProcessor
from pipecat.workers.runner import WorkerRunner
from websockets.asyncio.client import connect

SAMPLE_RATE = 16_000
FRAME_BYTES = 640
MAX_TURN_FRAMES = 350
OLLAMA = "http://127.0.0.1:11434/api/chat"


class NoHTTPRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class NoWebSocketRedirect(connect):
    def process_redirect(self, error):
        return error


@dataclass
class Utterance(DataFrame):
    pcm: bytes


class TurnDetector:
    def __init__(self):
        self.vad = SileroVADAnalyzer(sample_rate=SAMPLE_RATE)
        self.vad.set_sample_rate(SAMPLE_RATE)
        self.preroll = []
        self.frames = []

    async def accept(self, pcm):
        state = await self.vad.analyze_audio(pcm)
        if self.frames:
            self.frames.append(pcm)
            if state == VADState.QUIET or len(self.frames) >= MAX_TURN_FRAMES:
                turn = b"".join(self.frames)
                self.frames.clear()
                self.preroll.clear()
                return turn
        elif state == VADState.SPEAKING:
            self.frames = [*self.preroll, pcm]
            self.preroll.clear()
        else:
            self.preroll = [*self.preroll[-14:], pcm]
        return None


class VoiceReply(FrameProcessor):
    def __init__(self, recognizer, model_name):
        super().__init__()
        self.recognizer = recognizer
        self.model_name = model_name
        self.history = []
        self.done = asyncio.Event()
        self.done.set()

    def respond(self, pcm):
        samples = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768
        segments, info = self.recognizer.transcribe(samples, beam_size=1)
        spoken = " ".join(segment.text.strip() for segment in segments).strip()[:1500]
        if not spoken:
            return b""
        language = "Tamil" if info.language == "ta" or any("\u0b80" <= char <= "\u0bff" for char in spoken) else "English"
        turns = [*self.history, {"role": "user", "content": spoken}]
        payload = json.dumps({
            "model": self.model_name,
            "stream": False,
            "options": {"num_predict": 72},
            "messages": [{
                "role": "system",
                "content": f"You are the GTG Voice AI assistant. Reply in {language} in one short sentence.",
            }, *turns],
        }).encode()
        opener = build_opener(ProxyHandler({}), NoHTTPRedirect())
        with opener.open(Request(OLLAMA, data=payload, headers={"Content-Type": "application/json"}), timeout=12) as response:
            answer = json.loads(response.read(128 * 1024))["message"]["content"].strip()[:320]
        if not answer:
            return b""
        voice = "ta" if language == "Tamil" else "en"
        tts = subprocess.run(["espeak-ng", "--stdout", "-v", voice, "--stdin"],
                             input=answer.encode(), capture_output=True, check=True, timeout=8)
        # espeak-ng's stdout WAV has an open-ended header. Read a bounded amount.
        with wave.open(io.BytesIO(tts.stdout), "rb") as audio:
            if audio.getnchannels() != 1 or audio.getsampwidth() != 2:
                raise RuntimeError("Unexpected synthesizer format")
            rate = audio.getframerate()
            if not 8000 <= rate <= 48000:
                raise RuntimeError("Unexpected synthesizer sample rate")
            mono = np.frombuffer(audio.readframes(rate * 10), dtype="<i2")
        if not mono.size:
            return b""
        new_samples = np.arange(int(mono.size * SAMPLE_RATE / rate)) * (rate / SAMPLE_RATE)
        converted = np.interp(new_samples, np.arange(mono.size), mono).astype("<i2")
        self.history = [*turns, {"role": "assistant", "content": answer}][-6:]
        return converted.tobytes()

    async def process_frame(self, frame, direction):
        await super().process_frame(frame, direction)
        if isinstance(frame, Utterance):
            pcm = await asyncio.to_thread(self.respond, frame.pcm)
            await self.push_frame(OutputAudioRawFrame(pcm, SAMPLE_RATE, 1), direction)
        else:
            await self.push_frame(frame, direction)


class Playback(FrameProcessor):
    def __init__(self, connection, reply):
        super().__init__()
        self.connection = connection
        self.reply = reply

    async def process_frame(self, frame, direction):
        await super().process_frame(frame, direction)
        if isinstance(frame, OutputAudioRawFrame):
            try:
                for offset in range(0, len(frame.audio), FRAME_BYTES):
                    chunk = frame.audio[offset:offset + FRAME_BYTES].ljust(FRAME_BYTES, b"\0")
                    await self.connection.send(chunk)
                    await asyncio.sleep(0.02)
            finally:
                self.reply.done.set()
        else:
            await self.push_frame(frame, direction)


def settings():
    endpoint = urlsplit(os.environ["GTG_AGENT_URL"])
    token = os.environ["GTG_AGENT_TOKEN"]
    if (endpoint.scheme != "wss" or endpoint.hostname not in {"127.0.0.1", "::1", "localhost"}
            or endpoint.username is not None or endpoint.query or endpoint.fragment
            or not re.fullmatch(r"/v1/voice/agent/[a-z0-9][a-z0-9-]{0,47}", endpoint.path)
            or not re.fullmatch(r"[A-Za-z0-9_-]{43}", token)):
        raise ValueError("Agent requires a loopback WSS address, device ID and agent token")
    whisper_path = Path(os.environ["GTG_WHISPER_MODEL"]).resolve(strict=True)
    if not whisper_path.is_dir():
        raise ValueError("Provide an existing local Whisper model directory")
    return endpoint.geturl(), token, whisper_path


async def main():
    endpoint, token, whisper_path = settings()
    tls = ssl.create_default_context(cafile=os.environ.get("GTG_AGENT_CA"))
    model = WhisperModel(str(whisper_path), device="cpu", compute_type="int8", local_files_only=True)
    detector = TurnDetector()
    async with NoWebSocketRedirect(endpoint, additional_headers={"Authorization": f"Bearer {token}"},
                                   ssl=tls, max_size=FRAME_BYTES, max_queue=8, proxy=None) as connection:
        while True:
            message = await connection.recv()
            if message == "ready":
                break
            if message != "waiting":
                raise ValueError("Invalid relay response")
        reply = VoiceReply(model, os.environ.get("GTG_OLLAMA_MODEL", "qwen2.5:3b"))
        worker = PipelineWorker(Pipeline([reply, Playback(connection, reply)]), idle_timeout_secs=None)
        @worker.event_handler("on_pipeline_error")
        async def on_error(_worker, _frame):
            await connection.close(1011, "voice agent failed")

        runner = WorkerRunner()
        await runner.add_workers(worker)
        run_task = asyncio.create_task(runner.run())

        async def receive():
            async for message in connection:
                if not isinstance(message, bytes) or len(message) != FRAME_BYTES:
                    raise ValueError("Unexpected relay audio")
                # This first version uses one conversation turn at a time.
                if reply.done.is_set():
                    pcm = await detector.accept(message)
                    if pcm:
                        reply.done.clear()
                        await worker.queue_frame(Utterance(pcm))

        receiver = asyncio.create_task(receive())
        try:
            done, _ = await asyncio.wait({receiver, run_task}, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()
        finally:
            receiver.cancel()
            await asyncio.gather(receiver, return_exceptions=True)
            if not run_task.done():
                await runner.cancel()
            await run_task


if __name__ == "__main__":
    logger.remove()
    logger.add(sys.stderr, level="WARNING", diagnose=False, backtrace=False)
    try:
        asyncio.run(main())
    except (OSError, ValueError, KeyError, RuntimeError):
        raise SystemExit("Voice agent stopped. Check local model, audio tools and relay configuration.") from None
