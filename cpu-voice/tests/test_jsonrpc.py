import json
import os
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from agent.mcp_tools import Tools, ToolError

class Handler(BaseHTTPRequestHandler):
    seen=[]
    def log_message(self,*args): pass
    def do_POST(self):
        req=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        Handler.seen.append((req,self.headers.get("x-mcp-api-key")))
        m=req["method"]
        if m=="notifications/initialized":
            self.send_response(202);self.end_headers();return
        if m=="initialize":
            result={"protocolVersion":"2025-03-26","capabilities":{"tools":{}},"serverInfo":{"name":"fixture","version":"1"}}
        elif m=="tools/list":
            result={"tools":[{"name":"get_status","inputSchema":{"type":"object","properties":{"account_id":{"type":"integer"},"query":{"type":"string"}},"required":["account_id","query"]}}]}
        else:
            result={"content":[{"type":"text","text":"fixture response"}]}
        raw=json.dumps({"jsonrpc":"2.0","id":req["id"],"result":result}).encode()
        self.send_response(200); self.send_header("Content-Type","application/json");self.send_header("Content-Length",str(len(raw)));self.end_headers();self.wfile.write(raw)

class LegacyTest(unittest.IsolatedAsyncioTestCase):
    async def test_lifecycle_and_scope(self):
        server=ThreadingHTTPServer(("127.0.0.1",0),Handler)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        os.environ["TEST_MCP_KEY"]="synthetic-fixture-key"
        cfg=[{"name":"fixture","transport":"jsonrpc","url":f"http://127.0.0.1:{server.server_port}/mcp","headers_from":{"x-mcp-api-key":"TEST_MCP_KEY"},"allow_tools":{"get_status":{"read_only":True,"allowed_args":["query"],"fixed_args":{"account_id":77}}}}]
        try:
            async with Tools(cfg) as tools:
                self.assertEqual(list(tools.registry),["fixture__get_status"])
                with self.assertRaises(ToolError): await tools.call("fixture__get_status",{"query":"x","account_id":99})
                self.assertIn("fixture response",await tools.call("fixture__get_status",{"query":"x"}))
            self.assertEqual(Handler.seen[-1][0]["params"]["arguments"],{"query":"x","account_id":77})
            self.assertEqual(Handler.seen[-1][1],"synthetic-fixture-key")
        finally:
            server.shutdown();server.server_close()
            os.environ.pop("TEST_MCP_KEY",None)

class StreamableHTTPTest(unittest.IsolatedAsyncioTestCase):
    async def test_real_sdk_transport(self):
        import socket,asyncio,uvicorn
        from mcp.server.fastmcp import FastMCP
        m=FastMCP("Synthetic HTTP MCP",stateless_http=True,json_response=True)
        @m.tool()
        def service_info() -> dict:
            """Synthetic test data."""
            return {"service":"available"}
        sock=socket.socket()
        sock.bind(("127.0.0.1",0))
        port=sock.getsockname()[1]
        server=uvicorn.Server(uvicorn.Config(m.streamable_http_app(),log_level="error",access_log=False))
        th=threading.Thread(target=lambda:server.run(sockets=[sock]),daemon=True)
        th.start()
        try:
            for _ in range(100):
                if server.started:break
                await asyncio.sleep(.05)
            self.assertTrue(server.started)
            cfg=[{"name":"httpfixture","transport":"http","url":f"http://127.0.0.1:{port}/mcp","allow_tools":{"service_info":{"read_only":True,"allowed_args":[]}}}]
            async with Tools(cfg) as t:
                data=await t.call("httpfixture__service_info",{})
                self.assertIn("available",data)
        finally:
            server.should_exit=True
            await asyncio.to_thread(th.join,5)
            sock.close()
