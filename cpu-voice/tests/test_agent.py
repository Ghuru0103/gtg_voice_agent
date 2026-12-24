import asyncio
import io
import json
import os
import tempfile
import unittest
import uuid
import wave
from pathlib import Path

os.environ["VOICE_AGENT_TOKEN"]="test-only-token-at-least-24-characters"
os.environ["VOICE_AGENT_DEMO"]="1"
os.environ["MCP_CONFIG"]="mcp.demo.json"

from fastapi.testclient import TestClient
from agent.app import app,engine,validate_wav
from agent.mcp_tools import Tools,load_config,ToolError
from agent.conversation import Conversations

AUTH={"Authorization":"Bearer "+os.environ["VOICE_AGENT_TOKEN"]}

class APITest(unittest.TestCase):
    def setUp(self):
        self.client=TestClient(app)
        self.sid=str(uuid.uuid4())
    def test_auth(self):
        self.assertEqual(self.client.get("/api/health").status_code,401)
        self.assertEqual(self.client.get("/api/health",headers=AUTH).json()["mode"],"demo")
    def test_home(self):
        r=self.client.get("/")
        self.assertEqual(r.status_code,200)
        self.assertIn("GTG Voice",r.text)
        self.assertIn("frame-ancestors 'none'",r.headers["content-security-policy"])
    def test_tamil(self):
        r=self.client.post("/api/text",headers=AUTH,json={"session_id":self.sid,"language":"ta","text":"வணக்கம்"})
        self.assertEqual(r.status_code,200,r.text)
        self.assertIn("வணக்கம்",r.json()["reply"])
        self.assertIsNone(r.json()["audio_b64"])
    def test_actual_mcp(self):
        r=self.client.post("/api/text",headers=AUTH,json={"session_id":self.sid,"language":"en","text":"status"})
        self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(r.json()["tools"],["demo__status"],r.text)
        self.assertIn("open",r.json()["reply"])
    def test_invalid_session(self):
        r=self.client.post("/api/text",headers=AUTH,json={"session_id":"invalid","text":"x"})
        self.assertEqual(r.status_code,422)
    def test_invalid_language(self):
        r=self.client.post("/api/text",headers=AUTH,json={"session_id":self.sid,"language":"fr","text":"x"})
        self.assertEqual(r.status_code,422)
    def test_wav_validation(self):
        r=self.client.post("/api/voice",headers=AUTH,files={"audio":("not.wav",b"bad","audio/wav")},data={"session_id":self.sid})
        self.assertEqual(r.status_code,422)
        buf=io.BytesIO()
        with wave.open(buf,"wb") as w:
            w.setnchannels(1);w.setsampwidth(2);w.setframerate(16000);w.writeframes(b"\0"*3200*2)
        # Silence as an input, not generated speech or music.
        r=self.client.post("/api/voice",headers=AUTH,files={"audio":("silence.wav",buf.getvalue(),"audio/wav")},data={"session_id":self.sid})
        self.assertEqual(r.status_code,503)
    def test_reset(self):
        self.client.post("/api/text",headers=AUTH,json={"session_id":self.sid,"text":"Hello"})
        self.assertIn(self.sid,engine.sessions)
        self.assertEqual(self.client.post("/api/reset",headers=AUTH,json={"session_id":self.sid}).status_code,200)
        self.assertNotIn(self.sid,engine.sessions)
    def test_payload_limit(self):
        r=self.client.post("/api/text",headers=AUTH,content=b"x"*4000001)
        self.assertEqual(r.status_code,413)

class ToolTests(unittest.IsolatedAsyncioTestCase):
    async def test_real_stdio_list_and_deny(self):
        async with Tools(load_config()) as t:
            self.assertEqual(set(t.registry),{"demo__status","demo__list_tasks"})
            res=await t.call("demo__status",{})
            self.assertIn("demo_status",res)
            with self.assertRaises(ToolError):
                await t.call("demo__unsafe_write",{})
            with self.assertRaises(ToolError):
                await t.call("demo__status",{"extra":True})
    async def test_direct_tamil_grounding_without_llm(self):
        class FailingModel:
            def chat(self,*_): raise AssertionError("Exact reviewed alias must bypass the model")
        c=Conversations(FailingModel(),load_config())
        reply,lang,used=await c.turn("டெமோ சேவையின் நிலை என்ன?","ta",str(uuid.uuid4()))
        self.assertEqual(used,["demo__status"])
        self.assertIn("திறந்திருக்கு",reply)
    async def test_model_selected_tool_template_prevents_contradiction(self):
        class Contradicts:
            def __init__(self): self.calls=0
            def chat(self,*_):
                self.calls+=1
                if self.calls==1: return {"tool_calls":[{"id":"fixture","function":{"name":"demo__status","arguments":"{}"}}]}
                return {"content":"Service is closed."}
        model=Contradicts();c=Conversations(model,load_config())
        reply,_,used=await c.turn("Is the demo service open right now?","en",str(uuid.uuid4()))
        self.assertEqual(model.calls,1)
        self.assertEqual(reply,"The demo service is open.")
        self.assertEqual(used,["demo__status"])
    async def test_unguarded_status_fails_closed(self):
        class Hallucinator:
            def chat(self,*_): return {"content":"Service is open."}
        c=Conversations(Hallucinator(),[])
        reply,_,used=await c.turn("What is the product status?","en",str(uuid.uuid4()))
        self.assertFalse(used)
        self.assertIn("couldn't retrieve",reply)
    async def test_no_tools_on_unverified_phone(self):
        class Spy:
            def chat(self,messages,tools=None):
                self.tools=tools
                return {"content":"hello"}
        spy=Spy()
        c=Conversations(spy,load_config())
        await c.turn("hello","en",str(uuid.uuid4()),False)
        self.assertIsNone(spy.tools)
    def test_disallow_mutation_and_insecure_url(self):
        prev=os.environ["MCP_CONFIG"]
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"mcp.json"
            os.environ["MCP_CONFIG"]=str(p)
            p.write_text(json.dumps([{"name":"a","transport":"http","url":"http://example.org/mcp","allow_tools":{}}]))
            with self.assertRaises(ValueError): load_config()
            p.write_text(json.dumps([{"name":"a","transport":"http","url":"https://example.org/mcp","allow_tools":{"write":{"read_only":False}}}]))
            with self.assertRaises(ValueError): load_config()
        os.environ["MCP_CONFIG"]=prev
if __name__=="__main__": unittest.main()
