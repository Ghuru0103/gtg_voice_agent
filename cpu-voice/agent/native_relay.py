"""Optional compatible client for the repository's existing GTG Android TLS relay.
Runs one manually paired session. No SIM access, no outbound dialing, no recording.
"""
from __future__ import annotations
import asyncio
import collections
import io
import math
import os
import re
import ssl
import struct
import uuid
import wave
from urllib.parse import urlsplit
from websockets.asyncio.client import connect
from .conversation import Conversations
from .mcp_tools import load_config
from .models import Models

RATE=16000
FRAME=640
class NoRedirect(connect):
    def process_redirect(self,error):
        return error

def settings():
    url=os.environ["GTG_AGENT_URL"]
    u=urlsplit(url)
    token=os.environ["GTG_AGENT_TOKEN"]
    if (u.scheme!="wss" or u.hostname not in {"127.0.0.1","::1","localhost"} or u.username is not None or u.password is not None or u.query or u.fragment or not re.fullmatch(r"/v1/voice/agent/[a-z0-9][a-z0-9-]{0,47}",u.path) or not re.fullmatch(r"[A-Za-z0-9_-]{43}",token)):
        raise ValueError("Expected private loopback TLS relay endpoint and scoped agent token")
    lang=os.getenv("GTG_VOICE_LANGUAGE","ta")
    if lang not in {"ta","en","auto"}: raise ValueError("Unsupported language")
    return url,token,lang

def wav(pcm:bytes,rate:int=RATE)->bytes:
    buf=io.BytesIO()
    with wave.open(buf,"wb") as f:
        f.setnchannels(1);f.setsampwidth(2);f.setframerate(rate);f.writeframes(pcm)
    return buf.getvalue()

def to_relay_pcm(data:bytes)->bytes:
    """Convert 24 kHz mono PCM reply to 16 kHz for the existing APK."""
    with wave.open(io.BytesIO(data),"rb") as f:
        rate,n=f.getframerate(),f.getnframes()
        if (f.getnchannels(),f.getsampwidth(),rate)!=(1,2,24000) or not 1<=n<=24000*30:
            raise ValueError("Unexpected TTS format")
        raw=f.readframes(n)
    if len(raw)!=2*n: raise ValueError("Truncated PCM")
    src=struct.unpack("<"+"h"*n,raw)
    output=[]
    for i in range(n*2//3):
        j=i*3//2
        frac=i*3%2
        output.append((src[j]+src[min(j+1,n-1)])//2 if frac else src[j])
    return struct.pack("<"+"h"*len(output),*output)

class Detector:
    def __init__(self,energy=450,silence_frames=35,max_frames=350):
        self.energy=energy;self.limit=silence_frames;self.max_frames=max_frames;self.reset()
    def reset(self):
        self.preroll=collections.deque(maxlen=10);self.frames=[];self.quiet=0;self.voiced=0
    def accept(self,frame):
        if not isinstance(frame,bytes) or len(frame)!=FRAME: raise ValueError("Invalid relay frame")
        samples=struct.unpack("<320h",frame)
        active=math.sqrt(sum(x*x for x in samples)/len(samples))>=self.energy
        if not self.frames and not active:
            self.preroll.append(frame);return None
        if not self.frames:
            self.frames=list(self.preroll)
        self.frames.append(frame)
        if active: self.voiced+=1;self.quiet=0
        else:self.quiet+=1
        if self.quiet>=self.limit or len(self.frames)>=self.max_frames:
            result=b"".join(self.frames[:len(self.frames)-max(0,self.quiet-10)]) if self.voiced>=5 else None
            self.reset()
            return result
        return None

async def run():
    url,token,lang=settings()
    tls=ssl.create_default_context(cafile=os.getenv("GTG_AGENT_CA"))
    models=Models()
    engine=Conversations(models,load_config())
    sid=str(uuid.uuid4());detector=Detector()
    busy=asyncio.Event()
    pending=asyncio.Queue(maxsize=1)
    async with NoRedirect(url,additional_headers={"Authorization":"Bearer "+token},ssl=tls,max_size=FRAME,max_queue=8,proxy=None,open_timeout=10) as ws:
        async with asyncio.timeout(20):
            while True:
                msg=await ws.recv()
                if msg=="ready":break
                if msg!="waiting":raise ValueError("Unexpected relay control frame")
        async def receive():
            async for frame in ws:
                if not isinstance(frame,bytes) or len(frame)!=FRAME:
                    raise ValueError("Unexpected relay audio")
                if busy.is_set():
                    continue
                turn=detector.accept(frame)
                if turn:
                    busy.set();pending.put_nowait(turn)
        async def respond():
            while True:
                pcm=await pending.get()
                try:
                    transcript=await asyncio.to_thread(models.transcribe,wav(pcm),lang)
                    if not transcript.strip():continue
                    # Enrolled device != identified caller. Default to no tool data.
                    reply,reply_lang,_=await engine.turn(transcript[:1000],lang,sid,os.getenv("ALLOW_PHONE_PUBLIC_MCP")=="1")
                    voice=await asyncio.to_thread(models.speak,reply,reply_lang)
                    pcm16=to_relay_pcm(voice)
                    due=asyncio.get_running_loop().time()
                    for off in range(0,len(pcm16),FRAME):
                        await ws.send(pcm16[off:off+FRAME].ljust(FRAME,b"\0"))
                        due+=.02;await asyncio.sleep(max(0,due-asyncio.get_running_loop().time()))
                finally:
                    pending.task_done();detector.reset();busy.clear()
        tasks=[asyncio.create_task(receive()),asyncio.create_task(respond())]
        try:
            done,_=await asyncio.wait(tasks,return_when=asyncio.FIRST_COMPLETED)
            for task in done: task.result()
        finally:
            for task in tasks: task.cancel()
            await asyncio.gather(*tasks,return_exceptions=True)
            engine.reset(sid)

if __name__=="__main__":
    try: asyncio.run(run())
    except Exception: raise SystemExit("Relay session stopped: check local relay, token and model readiness.") from None
