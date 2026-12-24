from __future__ import annotations

import asyncio
import json
import os
import time
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Any
from uuid import uuid4

import httpx
from jsonschema import Draft202012Validator, FormatChecker
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

class MCPError(Exception):
    pass

def bounded(value: Any, limit: int = 36000) -> Any:
    try:
        data = json.dumps(value, ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError):
        raise MCPError("Invalid MCP response") from None
    if len(data.encode("utf-8")) > limit:
        raise MCPError("MCP result too large; narrow your query or use a smaller page size.")
    return value

class MCPClient:
    def __init__(self, config: dict):
        self.config = config
        self.headers = {k: os.environ[v] for k,v in config.get("headers_env", {}).items()}
        if "authorization" in {k.lower() for k in self.headers}:
            key = next(k for k in self.headers if k.lower() == "authorization")
            if not self.headers[key].lower().startswith("bearer "):
                self.headers[key] = "Bearer " + self.headers[key]
        self.http = httpx.AsyncClient(timeout=20, follow_redirects=False, trust_env=False, limits=httpx.Limits(max_connections=10))
        self.cache: dict[str, dict] = {}
        self.expiry = 0.
        self._lock = asyncio.Lock()
        self._session_id: str | None = None
        self.protocol = "2025-03-26"

    async def close(self):
        await self.http.aclose()

    async def _rpc(self, method: str, params: dict | None = None, notify=False):
        request_id = uuid4().hex
        payload = {"jsonrpc": "2.0", "method": method, "params": params or {}}
        if not notify:
            payload["id"] = request_id
        headers = {"Accept": "application/json, text/event-stream", **self.headers}
        if self._session_id:
            headers["Mcp-Session-Id"] = self._session_id
        if method != "initialize":
            headers["MCP-Protocol-Version"] = self.protocol
        try:
            async with self.http.stream("POST", self.config["url"], json=payload, headers=headers) as response:
                response.raise_for_status()
                if response.headers.get("mcp-session-id"):
                    self._session_id = response.headers["mcp-session-id"]
                body = bytearray()
                if notify and response.status_code in {200, 202, 204}:
                    return {}
                async for chunk in response.aiter_bytes():
                    body.extend(chunk)
                    if len(body) > 256_000:
                        raise MCPError("MCP response exceeded limit")
                data = json.loads(body)
        except (httpx.HTTPError, ValueError):
            raise MCPError("MCP unavailable or rejected the request; check endpoint, credentials and permissions.") from None
        if not isinstance(data, dict) or data.get("id") != request_id or data.get("jsonrpc") != "2.0" or "error" in data or "result" not in data:
            raise MCPError("MCP returned an error or invalid response")
        return data["result"]

    @asynccontextmanager
    async def _sdk_session(self):
        # An operator selects this standard MCP transport. It supports JSON/SSE,
        # MCP-session negotiation and standard protocol lifecycle.
        async with asyncio.timeout(30):
            def safe_client(headers=None, timeout=None, auth=None):
                return httpx.AsyncClient(headers=headers,timeout=timeout or 20,auth=auth,
                                         follow_redirects=False,trust_env=False,
                                         limits=httpx.Limits(max_connections=5))
            async with streamablehttp_client(self.config["url"], headers=self.headers, timeout=15, sse_read_timeout=20,
                                              httpx_client_factory=safe_client) as (read, write, _):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    yield session

    async def discover(self, force=False):
        now = time.monotonic()
        if not force and now < self.expiry:
            return self.cache
        async with self._lock:
            if not force and time.monotonic() < self.expiry:
                return self.cache
            discovered = []
            try:
                if self.config.get("transport", "jsonrpc") == "streamable_http":
                    async with self._sdk_session() as session:
                        cursor = None
                        for _ in range(10):
                            res = await session.list_tools(cursor=cursor)
                            discovered.extend(t.model_dump(mode="json", exclude_none=True) for t in res.tools)
                            cursor = res.nextCursor
                            if not cursor:
                                break
                        else:
                            raise MCPError("Tool discovery pagination limit")
                else:
                    self._session_id = None
                    init = await self._rpc("initialize", {"protocolVersion": self.protocol, "capabilities": {}, "clientInfo": {"name":"gtg-chatbot", "version":"1.0.0"}})
                    self.protocol = init.get("protocolVersion", self.protocol)
                    await self._rpc("notifications/initialized", notify=True)
                    cursor = None
                    for _ in range(10):
                        res = await self._rpc("tools/list", {"cursor":cursor} if cursor else {})
                        discovered.extend(res["tools"])
                        cursor = res.get("nextCursor")
                        if not cursor:
                            break
                    else:
                        raise MCPError("Tool discovery pagination limit")
                cache = {}
                for raw in discovered:
                    name = raw.get("name")
                    if name not in self.config["tools"]:
                        continue
                    schema = raw.get("inputSchema")
                    if not isinstance(schema, dict) or schema.get("type") != "object" or not isinstance(schema.get("properties", {}), dict):
                        continue
                    Draft202012Validator.check_schema(schema)
                    # Remote references could fetch untrusted schemas. Only accept local refs.
                    def check_refs(v):
                        if isinstance(v, dict):
                            for k,x in v.items():
                                if k in {"$ref","$dynamicRef","$recursiveRef"} and (not isinstance(x,str) or not x.startswith("#")):
                                    raise MCPError("Unsupported remote schema reference")
                                check_refs(x)
                        elif isinstance(v,list):
                            for x in v: check_refs(x)
                    check_refs(schema)
                    cache[name] = {"name":name,"description":str(raw.get("description",""))[:500],"schema":schema,
                                   "mode":self.config["tools"][name]["mode"]}
                self.cache = cache
                self.expiry = time.monotonic()+60
                return cache
            except MCPError:
                raise
            except Exception:
                raise MCPError("MCP discovery failed; verify credentials and endpoint.") from None

    async def validate(self, name, args):
        specs = await self.discover()
        if name not in specs:
            raise MCPError("Tool is not available or allowlisted.")
        if not isinstance(args,dict):
            raise MCPError("Expected object arguments")
        schema = specs[name]["schema"]
        clean = dict(args)
        fixed = self.config.get("scope", {})
        for k,v in fixed.items():
            if k in clean and (type(clean[k]) is not type(v) or clean[k]!=v):
                raise MCPError("Scope override rejected")
            if k not in schema.get("properties",{}):
                raise MCPError("Configured scope is missing from tool schema.")
            clean[k]=v
        for k in ("account_id", "branch_id"):
            if k in schema.get("properties",{}) and k not in fixed:
                raise MCPError("Configure fixed GTG account and branch before using these tools.")
        # Even schemas allowing extra properties cannot introduce hidden arguments.
        unknown=set(clean)-set(schema.get("properties",{}))
        if unknown:
            raise MCPError("Unexpected argument: "+", ".join(sorted(unknown)))
        if "size" in clean and (type(clean["size"]) is not int or not 1 <= clean["size"] <= 25):
            raise MCPError("Page size must be 1–25")
        if "size" in schema.get("properties",{}) and "size" not in clean:
            clean["size"]=10
        # Common GTG dates require real calendar values, not just a regex match.
        for k,fmt in (("day","%Y-%m-%d"),("month","%Y-%m"),("visitDate","%Y-%m-%d"),
                      ("nextFollow","%Y-%m-%d"),("date","%Y-%m-%dT%H:%M"),("due","%Y-%m-%dT%H:%M")):
            if k in clean and isinstance(clean[k],str):
                # Custom tools may have other representations; apply this check only to
                # a known date-shaped string or GTG canonical date fields.
                if k=="due" and ("T" not in clean[k] or len(clean[k])!=16):
                    continue
                try:
                    if datetime.strptime(clean[k],fmt).strftime(fmt)!=clean[k]: raise ValueError()
                except ValueError:
                    raise MCPError("Invalid date or timestamp: "+k) from None
        bounded(clean, 8000)
        errors = list(Draft202012Validator(schema, format_checker=FormatChecker()).iter_errors(clean))
        if errors:
            err=errors[0]
            # Don't echo potentially sensitive values from schema validation.
            key=".".join(map(str,err.absolute_path))
            if err.validator=="required":
                missing=set(err.validator_value)-set(clean)
                raise MCPError("Missing required fields: "+", ".join(sorted(missing)))
            raise MCPError("Invalid "+(key or "arguments")+ " ("+str(err.validator)+")")
        return clean, specs[name]

    async def execute(self, name, args, write_approved=False):
        clean, spec = await self.validate(name,args)
        if spec["mode"] == "write" and not write_approved:
            raise MCPError("Write requires explicit confirmation.")
        try:
            if self.config.get("transport", "jsonrpc") == "streamable_http":
                async with self._sdk_session() as session:
                    result= (await session.call_tool(name,clean)).model_dump(mode="json",exclude_none=True)
            else:
                result=await self._rpc("tools/call",{"name":name,"arguments":clean})
            if not isinstance(result,dict) or result.get("isError"):
                raise MCPError("MCP rejected the operation. No success is confirmed; check permissions or records.")
            return bounded(result)
        except MCPError:
            raise
        except Exception:
            raise MCPError("MCP request failed. Check actual records before repeating a write.") from None
