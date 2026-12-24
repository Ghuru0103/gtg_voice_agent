import asyncio
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import httpx
from chatbot.config import Config, validated_url
from chatbot.app import create_app
from chatbot.engine import Engine
from chatbot.mcp_client import MCPClient, MCPError
from scripts import demo_mcp

TOKEN="test-token-012345678901234567890123456789"
AUTH={"Authorization":"Bearer "+TOKEN}

class FakeModel:
    def __init__(self): self.calls=0; self.reply={"content":"வணக்கம்! என்ன உதவி வேண்டும்?"}
    async def chat(self,messages,tools=None):
        self.calls+=1
        self.last_messages=messages
        self.last_tools=tools
        return self.reply
    async def close(self):pass

class Tests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.p=patch.dict(os.environ,{"CHATBOT_TOKEN":TOKEN})
        self.p.start()
        self.cfg=Config.load("config.demo.json")
        self.m=MCPClient(self.cfg.mcp)
        await self.m.http.aclose()
        self.m.http=httpx.AsyncClient(transport=httpx.ASGITransport(app=demo_mcp.app),base_url="http://127.0.0.1:8092")
        self.model=FakeModel()
        self.eng=Engine(self.cfg,self.m,self.model)
        self.app=create_app(self.cfg,self.eng)
        self.api=httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app),base_url="http://test")
        self.sid=(await self.api.post("/api/session",headers=AUTH,json={})).json()["session_id"]
        self.baseline=len(demo_mcp.records["tasks_list"])
    async def asyncTearDown(self):
        await self.api.aclose();await self.eng.close();self.p.stop()
        demo_mcp.records["tasks_list"]=demo_mcp.records["tasks_list"][:self.baseline]
    async def chat(self,text):
        res=await self.api.post("/api/chat",headers=AUTH,json={"session_id":self.sid,"message":text})
        self.assertEqual(res.status_code,200,res.text)
        return res.json()
    async def approve(self,p,decision="confirm",sid=None):
        return (await self.api.post("/api/confirm",headers=AUTH,json={"session_id":sid or self.sid,"proposal_id":p["id"],"decision":decision})).json()
    async def test_fast_list_and_no_model(self):
        result=await self.chat("list tasks")
        self.assertEqual(result["kind"],"result");self.assertEqual(result["path"],"direct")
        self.assertEqual(self.model.calls,0);self.assertGreaterEqual(result["data"]["structuredContent"]["total"],1)
    async def test_today_and_tamil(self):
        for command in ["பணிகள்","list calendar today","show leads"]:
            self.assertEqual((await self.chat(command))["kind"],"result")
        self.assertEqual((await self.chat("வணக்கம்"))["kind"],"answer")
        self.assertEqual(self.model.calls,0)
    async def test_write_proposal_confirm_then_replay(self):
        p=(await self.chat("schedule task | Synthetic note | 2027-01-15T10:00"))["proposal"]
        self.assertEqual(len(demo_mcp.records["tasks_list"]),self.baseline)
        self.assertEqual((await self.approve(p))["kind"],"result")
        self.assertEqual(len(demo_mcp.records["tasks_list"]),self.baseline+1)
        self.assertEqual((await self.approve(p))["kind"],"error")
    async def test_cancel_and_cross_session(self):
        p=(await self.chat("schedule task | Synthetic note | 2027-01-15T10:00"))["proposal"]
        other=self.eng.new_session()
        self.assertEqual((await self.approve(p,sid=other))["kind"],"error")
        self.assertEqual((await self.approve(p,"cancel"))["kind"],"answer")
        self.assertEqual(len(demo_mcp.records["tasks_list"]),self.baseline)
    async def test_new_message_invalidates_proposal(self):
        p=(await self.chat("schedule task | Synthetic note | 2027-01-15T10:00"))["proposal"]
        await self.chat("hello")
        self.assertEqual((await self.approve(p))["kind"],"error")
    async def test_model_natural_bilingual(self):
        out=await self.chat("இப்போது என்ன செய்யலாம்?")
        self.assertEqual(out["path"],"model")
        self.assertIn("வணக்கம்",out["message"])
        self.assertEqual(self.model.calls,1)
        self.assertIsNone(self.model.last_tools)
        await self.chat("show the tasks I should do")
        for t in self.model.last_tools:
            self.assertNotIn("account_id",t["function"]["parameters"]["properties"])
    async def test_tamil_first_no_unverified_model_tools(self):
        self.cfg.provider["tool_calling"]=False
        r=await self.chat("Create a task, please")
        self.assertEqual(r["kind"],"answer")
        self.assertIn("tool calling is disabled",r["message"])
        self.assertEqual(self.model.calls,0)
        self.assertEqual((await self.chat("list tasks"))["kind"],"result")
        self.assertEqual((await self.chat("schedule task | Safe synthetic | 2027-01-15T10:00"))["kind"],"proposal")
        r=await self.chat("எப்படி இருக்கீங்க?")
        self.assertEqual(r["kind"],"answer")
        self.assertEqual(self.model.calls,1)
        self.assertIsNone(self.model.last_tools)
    async def test_model_can_only_propose(self):
        self.model.reply={"tool_calls":[{"function":{"name":"tasks_create","arguments":{"title":"Synthetic","due":"2027-01-15T10:00"}}}]}
        out=await self.chat("Create a task")
        self.assertEqual(out["kind"],"proposal")
        self.assertEqual(len(demo_mcp.records["tasks_list"]),self.baseline)
    async def test_scope_override_denied(self):
        self.model.reply={"tool_calls":[{"function":{"name":"tasks_list","arguments":{"account_id":999}}}]}
        self.assertEqual((await self.chat("find my tasks"))["kind"],"error")
    async def test_unlisted_tool_denied(self):
        self.model.reply={"tool_calls":[{"function":{"name":"delete_everything","arguments":{}}}]}
        self.assertEqual((await self.chat("remove all"))["kind"],"error")
    async def test_invalid_required_and_multiple(self):
        self.model.reply={"tool_calls":[{"function":{"name":"tasks_create","arguments":{"due":"2027-01-15T10:00"}}}]}
        self.assertEqual((await self.chat("schedule"))["kind"],"error")
        self.model.reply={"tool_calls":[{"function":{"name":"tasks_list","arguments":{}}}]*2}
        self.assertEqual((await self.chat("tasks please"))["kind"],"error")
    async def test_http_auth_and_session(self):
        self.assertEqual((await self.api.post("/api/session",json={})).status_code,401)
        response=await self.api.post("/api/chat",headers=AUTH,json={"session_id":"x"*30,"message":"hello"})
        self.assertEqual(response.status_code,409)
        self.assertEqual((await self.api.get("/api/tools")).status_code,401)
    async def test_html_security_and_body_bound(self):
        r=await self.api.get("/")
        self.assertEqual(r.status_code,200);self.assertIn("frame-ancestors 'none'",r.headers["content-security-policy"])
        r=await self.api.post("/api/chat",headers=AUTH,json={"message":"x"*40000,"session_id":self.sid})
        self.assertEqual(r.status_code,413)
    async def test_server_side_scope_and_direct_write_block(self):
        with self.assertRaises(MCPError):await self.m.execute("tasks_create",{"title":"No","due":"2027-01-15T10:00"})
        with self.assertRaises(MCPError):await self.m.validate("tasks_list",{"branch_id":999})
    async def test_gtg_has_no_arbitrary_tasks_alias(self):
        self.cfg.mcp["routes"].pop("tasks_list")
        out=await self.chat("list tasks")
        self.assertEqual(out["kind"],"error");self.assertIn("not mapped",out["message"])
        self.cfg.mcp["routes"]["tasks_list"]="tasks_list"
    async def test_lead_and_followup_only_proposals(self):
        a=await self.chat("create lead | Example | 1234567890 | WhatsApp | Other | 2027-01-15")
        self.assertEqual(a["kind"],"proposal")
        b=await self.chat("schedule follow-up | Example | 2027-01-15T09:30 | 2027-01-16 | Call back requested")
        self.assertEqual(b["kind"],"proposal")
    async def test_secrets_not_in_discovery(self):
        result=await self.api.get("/api/tools",headers=AUTH)
        self.assertEqual(result.status_code,200)
        self.assertNotIn(TOKEN,result.text)
        self.assertNotIn("account_id",result.text)

class ConfigTests(unittest.TestCase):
    def test_reject_unsafe_urls(self):
        for value in ("http://example.com","ftp://localhost","http://127.0.0.1?key=abc","https://user:pass@example.com"):
            with self.assertRaises(ValueError):validated_url(value)
    def test_reject_no_auth(self):
        with patch.dict(os.environ,{"CHATBOT_TOKEN":""}):
            with self.assertRaises(ValueError):Config.load("config.demo.json")

if __name__=="__main__":unittest.main()

class ProviderTests(unittest.IsolatedAsyncioTestCase):
    async def test_ollama_request_cpu_options(self):
        from chatbot.model import LocalModel
        model=LocalModel({"kind":"ollama","url":"http://127.0.0.1:11434","model":"qwen3:0.6b","context":2048,"max_tokens":128,"timeout":30})
        await model.http.aclose()
        def handle(request):
            p=json.loads(request.content)
            self.assertEqual(request.url.path,"/api/chat")
            self.assertEqual(p["think"],False)
            self.assertEqual(p["options"]["num_ctx"],2048)
            self.assertEqual(p["options"]["num_predict"],128)
            self.assertEqual(p["keep_alive"],"15m")
            return httpx.Response(200,json={"message":{"content":"Synthetic"}})
        model.http=httpx.AsyncClient(transport=httpx.MockTransport(handle))
        try:self.assertEqual((await model.chat([{"role":"user","content":"Hi"}]))["content"],"Synthetic")
        finally:await model.close()
