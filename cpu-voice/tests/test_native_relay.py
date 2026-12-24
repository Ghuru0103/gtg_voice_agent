import os
import struct
import unittest
from unittest.mock import patch
from agent.native_relay import Detector, FRAME, settings, wav, to_relay_pcm

class NativeProtocolTests(unittest.TestCase):
    def test_detector(self):
        d=Detector(silence_frames=4)
        quiet=bytes(FRAME)
        voiced=struct.pack("<320h",*([1200]*320))
        for _ in range(8): self.assertIsNone(d.accept(quiet))
        for _ in range(5): self.assertIsNone(d.accept(voiced))
        for _ in range(3): self.assertIsNone(d.accept(quiet))
        turn=d.accept(quiet)
        self.assertIsInstance(turn,bytes)
        self.assertGreater(len(turn),FRAME*5)
        self.assertLess(len(turn),FRAME*20)
        with self.assertRaises(ValueError): d.accept(b"x")
    def test_pcm_sample_rate_conversion(self):
        # Synthetic silence tests byte/format compatibility only, not speech synthesis.
        self.assertEqual(len(to_relay_pcm(wav(bytes(48000),24000))),32000)
    def test_tls_scoping(self):
        with patch.dict(os.environ,{"GTG_AGENT_URL":"wss://127.0.0.1:8787/v1/voice/agent/demo","GTG_AGENT_TOKEN":"x"*43}):
            self.assertEqual(settings()[2],"ta")
        with patch.dict(os.environ,{"GTG_AGENT_URL":"wss://external.example/v1/voice/agent/demo","GTG_AGENT_TOKEN":"x"*43}):
            with self.assertRaises(ValueError): settings()
