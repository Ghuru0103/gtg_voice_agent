"""Portable launcher: defaults to loopback; LAN/Internet requires secure reverse proxy."""
import argparse,os,secrets
import uvicorn
p=argparse.ArgumentParser()
p.add_argument("--demo",action="store_true")
p.add_argument("--port",type=int,default=8765)
a=p.parse_args()
if "VOICE_AGENT_TOKEN" not in os.environ:
    os.environ["VOICE_AGENT_TOKEN"]=secrets.token_urlsafe(32)
    print("Copy this one-time launch token to the browser:",os.environ["VOICE_AGENT_TOKEN"],flush=True)
if a.demo:
    os.environ["VOICE_AGENT_DEMO"]="1"
    os.environ.setdefault("MCP_CONFIG","mcp.demo.json")
uvicorn.run("agent.app:app",host="127.0.0.1",port=a.port,access_log=False)
