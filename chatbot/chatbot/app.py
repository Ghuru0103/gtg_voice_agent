from __future__ import annotations
import os
import secrets
import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI, Depends, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field, ConfigDict
from typing import Literal, Annotated
from .config import Config
from .engine import Engine

WEB=Path(__file__).resolve().parents[1]/"web"

class ChatBody(BaseModel):
    model_config=ConfigDict(extra="forbid")
    session_id: str=Field(min_length=20,max_length=64)
    message: str=Field(min_length=1,max_length=4000)

class Confirmation(BaseModel):
    model_config=ConfigDict(extra="forbid")
    session_id: str=Field(min_length=20,max_length=64)
    proposal_id: str=Field(min_length=20,max_length=64)
    decision: Literal["confirm","cancel"]

def create_app(config=None,engine=None):
    cfg=config or Config.load(os.environ.get("CHATBOT_CONFIG","config.local.json"))
    runtime=engine or Engine(cfg)
    slots=asyncio.Semaphore(4)
    @asynccontextmanager
    async def lifecycle(app):
        yield
        await runtime.close()
    app=FastAPI(title="GTG Chatbot",docs_url=None,redoc_url=None,openapi_url=None,lifespan=lifecycle)

    @app.middleware("http")
    async def security(request:Request,call_next):
        # No credentials in query strings, no browser CORS. For authenticated JSON
        # mutation endpoints require Content-Length and bound request size.
        if request.method=="POST":
            length=request.headers.get("content-length")
            if request.headers.get("transfer-encoding") or length is None or not length.isdigit() or int(length)>32768:
                return JSONResponse({"detail":"Request requires known length <= 32 KiB."},status_code=413)
            if request.url.path!="/api/session" and not request.headers.get("content-type","").startswith("application/json"):
                return JSONResponse({"detail":"JSON required"},status_code=415)
        response=await call_next(request)
        response.headers.update({
            "Cache-Control":"no-store","X-Content-Type-Options":"nosniff",
            "X-Frame-Options":"DENY","Referrer-Policy":"no-referrer",
            "Content-Security-Policy":"default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self' data:; base-uri 'none'; frame-ancestors 'none'; form-action 'none'"
        })
        return response

    async def auth(request:Request):
        token=request.headers.get("authorization","")
        if not secrets.compare_digest(token.encode("utf-8"),("Bearer "+cfg.token).encode("utf-8")):
            raise HTTPException(401,"Authentication required")

    @app.get("/")
    async def index():return FileResponse(WEB/"index.html")
    @app.get("/app.js")
    async def js():return FileResponse(WEB/"app.js",media_type="text/javascript")
    @app.get("/style.css")
    async def css():return FileResponse(WEB/"style.css",media_type="text/css")
    @app.get("/health")
    async def health():return {"status":"ok"}
    @app.post("/api/session",dependencies=[Depends(auth)])
    async def session():
        try:return {"session_id":runtime.new_session(),"model":cfg.provider["model"]}
        except ValueError as e:raise HTTPException(429,str(e)) from None
    @app.get("/api/tools",dependencies=[Depends(auth)])
    async def list_tools():
        from .mcp_client import MCPError
        try:
            specs=await runtime.mcp.discover()
            return {"tools":[{"name":n,"mode":v["mode"]} for n,v in specs.items()],
                    "routes":cfg.mcp.get("routes",{})}
        except MCPError as e:raise HTTPException(503,str(e)) from None
    async def run(action):
        if slots.locked(): raise HTTPException(429,"Agent busy; retry later.")
        async with slots:
            try:return await action()
            except ValueError as e:raise HTTPException(409,str(e)) from None
    @app.post("/api/chat",dependencies=[Depends(auth)])
    async def chat(body:ChatBody):
        return await run(lambda:runtime.respond(body.session_id,body.message))
    @app.post("/api/confirm",dependencies=[Depends(auth)])
    async def confirm(body:Confirmation):
        return await run(lambda:runtime.confirm(body.session_id,body.proposal_id,body.decision))
    return app
