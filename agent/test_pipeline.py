"""Exercise the Pipecat turn-to-media path with synthetic model output."""
import asyncio

from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.worker import PipelineWorker
from pipecat.workers.runner import WorkerRunner

from main import FRAME_BYTES, Playback, TurnDetector, Utterance, VoiceReply


class CaptureOutput:
    def __init__(self):
        self.frames = []

    async def send(self, frame):
        self.frames.append(frame)


async def test():
    detector = TurnDetector()
    for _ in range(20):
        assert await detector.accept(bytes(FRAME_BYTES)) is None
    output = CaptureOutput()
    reply = VoiceReply(None, "test")
    reply.respond = lambda _: b"\x01\x00" * (FRAME_BYTES // 2 + 1)
    worker = PipelineWorker(Pipeline([reply, Playback(output, reply)]), idle_timeout_secs=None)
    runner = WorkerRunner()
    await runner.add_workers(worker)
    running = asyncio.create_task(runner.run())
    try:
        reply.done.clear()
        await worker.queue_frame(Utterance(bytes(FRAME_BYTES)))
        await asyncio.wait_for(reply.done.wait(), timeout=10)
        assert output.frames == [b"\x01\x00" * (FRAME_BYTES // 2), b"\x01" + bytes(FRAME_BYTES - 1)]
        print("Pipecat VAD and synthetic turn-to-PCM smoke test passed")
    finally:
        if not running.done():
            await runner.cancel()
        await running


if __name__ == "__main__":
    asyncio.run(test())
