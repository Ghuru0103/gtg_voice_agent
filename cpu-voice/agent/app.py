from __future__ import annotations

import asyncio
import base64
import hmac
import io
import os
import time
import uuid
import wave
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, File, Form, Header, HTTPException, UploadFile, Depends, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .conversation import Conversations, detect_language
from .demo import DemoModels
from .mcp_tools import load_config

BASE = Path(__file__).resolve().parents[1]
MAX_BODY = 4_000_000
DEMO = os.getenv("VOICE_AGENT_DEMO") == "1"
TOKEN = os.getenv("VOICE_AGENT_TOKEN", "")
if len(TOKEN)<24:
    raise RuntimeError("Set VOICE_AGENT_TOKEN to a random secret at least 24 characters long")
if DEMO:
    models=DemoModels()
else:
    from .models import Models
    models=Models()
engine=Conversations(models,load_config())
app=FastAPI(title="Tamil MCP Voice Agent",docs_url=None,redoc_url=None,openapi_url=None)

@app.middleware("http")
async def limits(request: Request, call_next):
    if request.method in {"POST","PUT","PATCH"}:
        try: n=int(request.headers.get("content-length","-1"))
        except ValueError: n=-1
        if n<0: return JSONResponse({"detail":"Content-Length required"},411)
        if n>MAX_BODY: return JSONResponse({"detail":"Request too large"},413)
    response=await call_next(request)
    response.headers["Cache-Control"]="no-store"
    response.headers["X-Content-Type-Options"]="nosniff"
    response.headers["Referrer-Policy"]="no-referrer"
    response.headers["X-Frame-Options"]="DENY"
    response.headers["Content-Security-Policy"]="default-src 'self'; script-src 'self'; style-src 'self'; media-src 'self' blob:; connect-src 'self'; img-src 'self' data:; object-src 'none'; frame-ancestors 'none'; base-uri 'none'"
    return response

def auth(authorization: str=Header(default="")):
    if not hmac.compare_digest(authorization.encode(),("Bearer "+TOKEN).encode()):
        raise HTTPException(401,"Authentication required")

def session(value:str)->str:
    try: return str(uuid.UUID(value))
    except ValueError: raise HTTPException(422,"session_id must be a UUID")

def validate_wav(data:bytes)->None:
    try:
        with wave.open(io.BytesIO(data),"rb") as w:
            rate=w.getframerate()
            frames=w.getnframes()
            if w.getnchannels()!=1 or w.getsampwidth()!=2 or not 8000<=rate<=48000 or not 0.1<=frames/rate<=30:
                raise ValueError()
            if len(w.readframes(frames))!=frames*2:
                raise ValueError()
    except (ValueError,wave.Error,EOFError,ZeroDivisionError):
        raise HTTPException(422,"Expected PCM16 mono WAV (8–48 kHz, 0.1–30 seconds)")

class TextTurn(BaseModel):
    session_id:str
    language:Literal["ta","en","auto"]="ta"
    text:str=Field(min_length=1,max_length=1000)
    speak:bool=False

@app.get("/")
async def home(): return FileResponse(BASE/"web"/"index.html")
app.mount("/static",StaticFiles(directory=BASE/"web"),name="static")

@app.get("/api/health",dependencies=[Depends(auth)])
async def health():
    return await asyncio.to_thread(models.health)

@app.post("/api/reset",dependencies=[Depends(auth)])
async def reset(body:dict):
    value=session(str(body.get("session_id","")))
    if engine.lock.locked(): raise HTTPException(429,"Agent busy; retry after the current turn")
    engine.reset(value)
    return {"ok":True}

async def execute(text, language, sid, speak, t0, timings, enable_tools=True):
    if not text.strip(): raise HTTPException(422,"No speech detected. Please try again.")
    t=time.perf_counter()
    reply,lang,used=await engine.turn(text[:1000],language,sid,enable_tools)
    timings["conversation_ms"]=round((time.perf_counter()-t)*1000)
    audio=None
    audio_error=None
    if speak and not DEMO:
        t=time.perf_counter()
        try:
            wav=await asyncio.to_thread(models.speak,reply,lang)
            if len(wav)>3_000_000: raise RuntimeError("Audio too large")
            audio=base64.b64encode(wav).decode("ascii")
        except Exception: audio_error="Speech model unavailable; text reply retained"
        timings["tts_ms"]=round((time.perf_counter()-t)*1000)
    timings["total_ms"]=round((time.perf_counter()-t0)*1000)
    return {"transcript":text,"reply":reply,"language":lang,"audio_b64":audio,"audio_error":audio_error,"tools":used,"timings":timings,"demo":DEMO}

@app.post("/api/text",dependencies=[Depends(auth)])
async def typed(body:TextTurn):
    sid=session(body.session_id)
    if engine.lock.locked(): raise HTTPException(429,"Agent busy; try again")
    async with engine.lock:
        return await execute(body.text,body.language,sid,body.speak,time.perf_counter(),{})

@app.post("/api/voice",dependencies=[Depends(auth)])
async def voice(audio:UploadFile=File(...),session_id:str=Form(...),language:Literal["ta","en","auto"]=Form("ta"),channel:Literal["browser","telephone"]=Form("browser")):
    sid=session(session_id)
    data=await audio.read(MAX_BODY+1)
    await audio.close()
    if len(data)>MAX_BODY: raise HTTPException(413,"Audio too large")
    validate_wav(data)
    if DEMO: raise HTTPException(503,"Demo has no speech models; start the real runtime")
    if engine.lock.locked(): raise HTTPException(429,"Agent busy; try again")
    # Telephone callers are unverified; only operator-reviewed public tools can be enabled.
    use_tools=channel=="browser" or os.getenv("ALLOW_PHONE_PUBLIC_MCP")=="1"
    async with engine.lock:
        t=time.perf_counter()
        try: transcript=await asyncio.to_thread(models.transcribe,data,language)
        except Exception: raise HTTPException(503,"Local ASR unavailable")
        timings={"asr_ms":round((time.perf_counter()-t)*1000)}
        return await execute(transcript,language,sid,True,t,timings,use_tools)
