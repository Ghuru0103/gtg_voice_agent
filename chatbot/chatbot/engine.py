from __future__ import annotations
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import datetime, timedelta
import json
import re
import time
from secrets import token_urlsafe
from typing import Any
import asyncio
from .mcp_client import MCPClient, MCPError
from .model import LocalModel, ModelError

@dataclass
class Session:
    used: float = field(default_factory=time.monotonic)
    history: list[dict] = field(default_factory=list)
    pending: dict | None = None
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)

class Engine:
    def __init__(self,config,mcp=None,model=None):
        self.config=config
        self.mcp=mcp or MCPClient(config.mcp)
        self.model=model or LocalModel(config.provider)
        self.sessions: OrderedDict[str,Session]=OrderedDict()

    async def close(self):
        await self.model.close()
        await self.mcp.close()

    def new_session(self):
        for sid,s in list(self.sessions.items()):
            if time.monotonic()-s.used>3600 and not s.lock.locked(): self.sessions.pop(sid,None)
        if len(self.sessions)>=100:
            for sid,s in list(self.sessions.items()):
                if not s.lock.locked(): self.sessions.pop(sid); break
            else: raise ValueError("Busy; retry later")
        sid=token_urlsafe(24); self.sessions[sid]=Session()
        return sid

    def get_session(self,sid):
        s=self.sessions.get(sid)
        if s is None or time.monotonic()-s.used>3600:
            raise ValueError("Session expired or unknown; start a new session.")
        s.used=time.monotonic()
        return s

    def route(self,message):
        text=" ".join(message.strip().lower().strip("?").split())
        today=datetime.now(self.config.timezone).date()
        dates={"today":today,"tomorrow":today+timedelta(days=1),"இன்று":today,"நாளை":today+timedelta(days=1)}
        if text in {"help","/help","commands","உதவி"}:
            return ("help",{})
        if text in {"hello","hi","hey","வணக்கம்","ஹாய்"}:
            return ("hello",{})
        # Exact bounded commands only. Don't interpret mixed, quoted, negated requests as actions.
        words={
          "list leads":"leads_list","show leads":"leads_list","leads":"leads_list","லீட்ஸ்":"leads_list",
          "list follow-ups":"followups_list","show follow-ups":"followups_list","followups":"followups_list","ஃபாலோ அப்":"followups_list",
          "list tasks":"tasks_list","show tasks":"tasks_list","tasks":"tasks_list","பணிகள்":"tasks_list",
          "list calendar":"calendar_list","show calendar":"calendar_list","calendar":"calendar_list","காலண்டர்":"calendar_list"
        }
        for phrase,alias in words.items():
            if text==phrase: return (alias,{})
            if text.startswith(phrase+" "):
                suffix=text[len(phrase)+1:]
                if suffix in dates: return (alias,{"day":dates[suffix].isoformat()})
                try:
                    d=datetime.strptime(suffix,"%Y-%m-%d").date()
                    if d.isoformat()==suffix: return (alias,{"day":suffix})
                except ValueError: pass
        # Safe write route design: each field must be given explicitly, prior to confirmation.
        if text.startswith("create lead |"):
            parts=[p.strip() for p in message.split("|")]
            if len(parts)==6:
                _,name,mobile,source,interest,visit=parts
                if not re.fullmatch(r"\+?[0-9]{7,15}",mobile):
                    raise MCPError("Mobile must include 7–15 digits (optional leading +).")
                try: datetime.strptime(visit,"%Y-%m-%d")
                except ValueError: raise MCPError("Visit date must be YYYY-MM-DD.") from None
                return ("lead_create",{"name":name,"mobile":mobile,"source":source,"interest":interest,"visitDate":visit})
        if text.startswith("schedule follow-up |"):
            parts=[p.strip() for p in message.split("|")]
            if len(parts)==5:
                _,customer,call_date,next_date,outcome=parts
                try:
                    datetime.strptime(call_date,"%Y-%m-%dT%H:%M");datetime.strptime(next_date,"%Y-%m-%d")
                except ValueError: raise MCPError("Use call timestamp YYYY-MM-DDTHH:mm and follow-up YYYY-MM-DD.") from None
                return ("followup_create",{"customer":customer,"date":call_date,"nextFollow":next_date,"outcome":outcome})
        if text.startswith("schedule task |"):
            parts=[p.strip() for p in message.split("|")]
            if len(parts)==3:
                _,title,due=parts
                try: datetime.strptime(due,"%Y-%m-%dT%H:%M")
                except ValueError: raise MCPError("Use due timestamp YYYY-MM-DDTHH:mm.") from None
                return ("task_create",{"title":title,"due":due})
        return None

    def help(self):
        return ("Quick commands (no language model): list leads; list calendar today; list follow-ups; list tasks. "
                "Write commands: create lead | NAME | MOBILE | SOURCE | INTEREST | YYYY-MM-DD; "
                "schedule follow-up | CUSTOMER | YYYY-MM-DDTHH:mm | YYYY-MM-DD | OUTCOME; "
                "schedule task | TITLE | YYYY-MM-DDTHH:mm. "
                "Only configured tools are available. Every write requires the Confirm button. Ask in Tamil or English for flexible conversation.")

    async def _perform(self,s,name,args):
        clean,spec=await self.mcp.validate(name,args)
        if spec["mode"]=="write":
            pending={"id":token_urlsafe(24),"tool":name,"arguments":clean,"expires":time.monotonic()+300}
            s.pending=pending
            return {"kind":"proposal","message":"Review the exact details before confirming. No write has occurred.",
                    "proposal":{k:v for k,v in pending.items() if k!="expires"}}
        result=await self.mcp.execute(name,clean)
        return {"kind":"result","message":"MCP returned the following data.","tool":name,"data":result}

    async def respond(self,sid,message):
        start=time.monotonic()
        s=self.get_session(sid)
        if s.lock.locked(): raise ValueError("Session already has a request in progress.")
        async with s.lock:
            s.pending=None # any new message supersedes old pending proposal
            try:
                selected=self.route(message)
                if selected:
                    alias,args=selected
                    if alias=="help": out={"kind":"answer","message":self.help()}
                    elif alias=="hello":out={"kind":"answer","message":"வணக்கம்! என்ன உதவி வேண்டும்?" if re.search(r"[\u0b80-\u0bff]",message) else "Hello! How can I help?"}
                    else:
                        routes=self.config.mcp.get("routes",{})
                        name=routes.get(alias)
                        if not name:
                            raise MCPError("This operation is not mapped to a configured MCP tool. GTG calendar events are not universal tasks.")
                        out=await self._perform(s,name,args)
                    out["path"]="direct"
                else:
                    out=await self._model_response(s,message)
                    out["path"]="model"
            except (MCPError,ModelError) as exc:
                out={"kind":"error","message":str(exc)}
            # Only plain chat is retained in memory; MCP data, secrets and tool arguments
            # never become context for later model calls.
            if out["kind"]=="answer" and out.get("path")=="model":
                s.history.extend([{"role":"user","content":message},{"role":"assistant","content":out["message"]}])
                s.history=s.history[-6:]
            out["latency_ms"]=round((time.monotonic()-start)*1000,1)
            return out

    async def _model_response(self,s,message):
        # Skip discovery and bulky tool prompts on ordinary conversation.
        # Candidate filtering is conservative: if no recognized workflow word,
        # prefer normal chat or ask the user to use an explicit quick command.
        workflow = re.search(r"\b(lead[s]?|follow[ -]?up[s]?|task[s]?|calendar|schedule|appointment[s]?|call[s]?|remind|reminder[s]?)\b|லீட்|பணி|ஃபாலோ|காலண்டர்|அழை|நினைவூட்ட|சந்திப்பு",message,re.I)
        if workflow and not self.config.provider.get("tool_calling",True):
            # Some Tamil-first local models use a different tool syntax. Do not
            # trust unverified output as native tool calls. Support every MCP
            # route through explicit deterministic commands instead.
            return {"kind":"answer","message":"This model's tool calling is disabled. Use an exact command for MCP actions. "+self.help()}
        if workflow:
            try:
                specs=await self.mcp.discover()
            except MCPError:
                specs={}
        else:
            specs={}
        functions=[]
        for name,spec in specs.items():
            # Offer sanitized top-level schema. The original is validated before invocation.
            schema=spec["schema"]
            tools_scope=self.config.mcp.get("scope",{})
            # Caller can never choose scope.
            props={k:v for k,v in schema.get("properties",{}).items() if k not in tools_scope and k not in {"branch_id","account_id"}}
            funcs={"type":"object","properties":props,
                   "required":[x for x in schema.get("required",[]) if x in props],"additionalProperties":False}
            functions.append({"type":"function","function":{"name":name,"description":spec["description"],"parameters":funcs}})
        system=("You are a concise bilingual assistant. Default to conversational Tamil if user writes Tamil, otherwise English. "
                "Never claim a task, lead or follow-up was created until an actual confirmed result. "
                "Use a tool only when the user specifically requests it. Ask for missing required fields; never invent customer names, mobile numbers, dates, sources, outcomes or IDs. "
                "Do not ask for or output credentials. Tool calls are proposals subject to policy. "
                "If no tool is available for a requested operation, say so. "
                f"Local date/time: {datetime.now(self.config.timezone).isoformat(timespec='minutes')}. "
                "Write short helpful answers; do not expose private reasoning. /no_think")
        if not functions:
            lang="Tamil (natural conversational Tamil, not transliteration)" if re.search(r"[\u0b80-\u0bff]",message) else "English"
            system=(f"Answer briefly and accurately in {lang}. Answer, do not repeat the question. "
                    "Do not claim external actions or invent facts. /no_think")
        msg=await self.model.chat([{"role":"system","content":system},*s.history,{"role":"user","content":message}],functions or None)
        calls=msg.get("tool_calls") or []
        if calls:
            if not self.config.provider.get("tool_calling",True):
                raise MCPError("Model tool calling is disabled; use an exact command.")
            if not isinstance(calls,list) or len(calls)!=1:
                raise MCPError("Please request one tool operation at a time.")
            try:
                f=calls[0]["function"]; name=f["name"]; args=f.get("arguments",{})
                if isinstance(args,str): args=json.loads(args)
            except (TypeError,KeyError,ValueError,IndexError):
                raise MCPError("Model returned malformed tool arguments.") from None
            if name not in specs: raise MCPError("Model selected an unavailable tool.")
            # Natural-language relative dates are not silently assumed by the app.
            return await self._perform(s,name,args)
        content=msg.get("content","")
        if not isinstance(content,str): content=""
        content=re.sub(r"<think>.*?</think>","",content,flags=re.S).strip()
        if "<think>" in content: content=content.split("<think>",1)[0].strip()
        return {"kind":"answer","message":content[:4000] or "Please clarify your request.","verified_tool_result":False}

    async def confirm(self,sid,proposal_id,decision):
        start=time.monotonic()
        s=self.get_session(sid)
        if s.lock.locked(): raise ValueError("Session already has a request in progress.")
        async with s.lock:
            p=s.pending
            if not p or p["id"]!=proposal_id or p["expires"]<=time.monotonic():
                return {"kind":"error","message":"Proposal expired, cancelled or already used.","latency_ms":0}
            s.pending=None # consume before network operation; no automated retry
            if decision=="cancel":
                return {"kind":"answer","message":"Cancelled. Nothing was written.","latency_ms":0}
            try:
                # Recheck allowlist and schema. Don't re-discover on each request unnecessarily,
                # but remote MCP remains responsible for live authorization.
                result=await self.mcp.execute(p["tool"],p["arguments"],write_approved=True)
                out={"kind":"result","tool":p["tool"],"message":"MCP confirmed this operation.","data":result}
            except MCPError as exc:
                out={"kind":"error","message":str(exc)+" Check the remote record before retrying; the write outcome may be uncertain."}
            out["latency_ms"]=round((time.monotonic()-start)*1000,1)
            return out
