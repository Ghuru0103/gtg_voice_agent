"""Offline integration smoke for actual MCP SDK streamable HTTP."""
import asyncio
import threading
import uvicorn
from mcp.server.fastmcp import FastMCP
from chatbot.mcp_client import MCPClient

server=FastMCP("synthetic-mcp",stateless_http=True,json_response=True)

@server.tool()
def tasks_list(account_id:int,branch_id:int)->dict:
    return {"items":[{"title":"Synthetic task"}],"account_id":account_id,"branch_id":branch_id}

async def main():
    service=uvicorn.Server(uvicorn.Config(server.streamable_http_app(),host="127.0.0.1",port=8093,access_log=False,log_level="warning"))
    task=asyncio.create_task(service.serve())
    while not service.started: await asyncio.sleep(.05)
    client=MCPClient({"url":"http://127.0.0.1:8093/mcp","transport":"streamable_http",
                      "scope":{"account_id":1,"branch_id":1},"tools":{"tasks_list":{"mode":"read"}}})
    try:
        specs=await client.discover()
        assert "tasks_list" in specs,specs
        result=await client.execute("tasks_list",{})
        assert "Synthetic task" in str(result),result
        print("MCP SDK streamable HTTP discovery and scoped call: PASS")
    finally:
        await client.close()
        service.should_exit=True
        await task
if __name__=="__main__":asyncio.run(main())
