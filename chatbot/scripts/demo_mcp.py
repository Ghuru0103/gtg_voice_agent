"""Isolated, intentionally synthetic MCP test server. Never connect to a live company."""
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from datetime import datetime
import uuid
import uvicorn

app=FastAPI()
scope={"account_id":{"type":"integer","minimum":1},"branch_id":{"type":"integer","minimum":1}}
date={"type":"string","pattern":r"^\d{4}-\d{2}-\d{2}$"}
stamp={"type":"string","pattern":r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$"}
def tool(name,mode,fields,required=()):
    return {"name":name,"description":mode+" synthetic demo record",
            "inputSchema":{"type":"object","properties":{**scope,**fields},
            "required":["account_id","branch_id",*required],"additionalProperties":False}}
list_fields={"day":date,"page":{"type":"integer","minimum":1},"size":{"type":"integer","minimum":1,"maximum":100}}
tools=[
    tool("leads_list","List",list_fields),
    tool("calendar_list","List",list_fields),
    tool("calls_list","List",list_fields),
    tool("tasks_list","List",list_fields),
    tool("tasks_create","Create",{"title":{"type":"string","minLength":1},"due":stamp},["title","due"]),
    tool("leads_create","Create",{"name":{"type":"string","minLength":1},"mobile":{"type":"string","pattern":r"^\+?[0-9]{7,15}$"},
      "source":{"enum":["WhatsApp","Instagram","Customer Referral"]},"interest":{"enum":["Other","Buying a vehicle"]},"visitDate":date},["name","mobile","source","interest","visitDate"]),
    tool("followups_create","Create",{"customer":{"type":"string","minLength":1},"date":stamp,
      "nextFollow":date,"outcome":{"enum":["Call back requested","Connected","No answer"]}},["customer","date","nextFollow","outcome"])
]
records={"leads_list":[{"id":"demo-01","name":"Synthetic Buyer","status":"New"}],
         "tasks_list":[{"id":"demo-task","title":"Review synthetic quote","due":"2027-01-15T09:00"}],
         "calendar_list":[],"calls_list":[]}
write_map={"tasks_create":"tasks_list","leads_create":"leads_list","followups_create":"calls_list"}
@app.post("/mcp")
async def mcp_endpoint(request:Request):
    req=await request.json();method=req.get("method")
    if method=="notifications/initialized":return Response(status_code=202)
    def reply(result):
        return JSONResponse({"jsonrpc":"2.0","id":req.get("id"),"result":result})
    if method=="initialize":
        return reply({"protocolVersion":"2025-03-26","serverInfo":{"name":"synthetic","version":"1.0"},"capabilities":{"tools":{}}})
    if method=="tools/list": return reply({"tools":tools})
    if method=="tools/call":
        args=req.get("params",{}).get("arguments",{});name=req.get("params",{}).get("name")
        if args.get("account_id")!=1 or args.get("branch_id")!=1:
            return reply({"isError":True,"content":[{"type":"text","text":"Scope violation"}]})
        if name in records:
            rows=records[name]
            if args.get("day"):
                day=args["day"]
                rows=[r for r in rows if any(str(r.get(k,"")).startswith(day) for k in ("due","visitDate","nextFollow"))]
            return reply({"structuredContent":{"items":rows[:args.get("size",10)],"total":len(rows)},"content":[],"isError":False})
        if name in write_map:
            record={**args,"id":str(uuid.uuid4())}
            records[write_map[name]].append(record)
            return reply({"structuredContent":record,"content":[],"isError":False})
    return JSONResponse({"jsonrpc":"2.0","id":req.get("id"),"error":{"code":-32601,"message":"Unknown method"}})
if __name__=="__main__":
    uvicorn.run(app,host="127.0.0.1",port=8092,access_log=False)
