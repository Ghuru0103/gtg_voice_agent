from __future__ import annotations

import json
import os
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo
from dataclasses import dataclass, field

def validated_url(value: str) -> str:
    parsed = urlsplit(value)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError("Use a fixed http(s) URL without credentials, query or fragment.")
    if parsed.scheme == "http" and parsed.hostname not in {"localhost", "127.0.0.1", "::1"}:
        raise ValueError("Non-loopback endpoints require HTTPS.")
    return value.rstrip("/")

@dataclass(frozen=True)
class Config:
    provider: dict
    timezone: ZoneInfo
    mcp: dict
    token: str = field(repr=False)

    @classmethod
    def load(cls, path: str | Path) -> "Config":
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ValueError("Invalid configuration")
        token = os.environ.get("CHATBOT_TOKEN", "")
        if len(token) < 32:
            raise ValueError("Set CHATBOT_TOKEN to a random secret of at least 32 characters.")
        p = dict(raw.get("provider", {}))
        kind = p.setdefault("kind", "ollama")
        if kind not in {"ollama", "openai-compatible"}:
            raise ValueError("Unsupported provider")
        p["url"] = validated_url(p.get("url", "http://127.0.0.1:11434"))
        if not isinstance(p.get("model", ""), str) or not p["model"] or len(p["model"]) > 128:
            raise ValueError("Model required")
        for key, default, lo, hi in [("context", 2048, 512, 32768), ("max_tokens", 256, 32, 2048), ("timeout", 45, 1, 120)]:
            val = p.setdefault(key, default)
            if type(val) is not int or not lo <= val <= hi:
                raise ValueError(f"Invalid {key}")
        if type(p.setdefault("tool_calling", True)) is not bool:
            raise ValueError("provider.tool_calling must be true or false")
        if p.get("api_key_env") and not os.environ.get(p["api_key_env"]):
            raise ValueError("Missing model provider credential")
        m = dict(raw.get("mcp", {}))
        m["url"] = validated_url(m["url"])
        if m.get("transport", "jsonrpc") not in {"jsonrpc", "streamable_http"}:
            raise ValueError("Unsupported MCP transport")
        scope = m.get("scope", {})
        if not isinstance(scope, dict) or len(scope) > 8:
            raise ValueError("Invalid fixed scope")
        if ("account_id" in scope) != ("branch_id" in scope):
            raise ValueError("GTG account and branch must both be supplied.")
        for key in ("account_id", "branch_id"):
            if key in scope and (type(scope[key]) is not int or scope[key] < 1):
                raise ValueError("Invalid GTG scope")
        tools = m.get("tools", {})
        if not tools or len(tools) > 64 or any(not isinstance(v, dict) or v.get("mode") not in {"read", "write"} for v in tools.values()):
            raise ValueError("Explicit read/write MCP tool allowlist required")
        for alias, name in m.get("routes", {}).items():
            if name not in tools:
                raise ValueError("Routes must target allowlisted tools")
            expected = "read" if alias.endswith("_list") else "write"
            if tools[name]["mode"] != expected:
                raise ValueError("Route and tool modes do not match")
        headers_env = m.get("headers_env", {})
        for name, env in headers_env.items():
            if name.lower() in {"host", "origin", "cookie", "content-length", "connection", "accept", "content-type", "mcp-session-id", "mcp-protocol-version"}:
                raise ValueError("Reserved header")
            if not isinstance(env, str) or not os.environ.get(env):
                raise ValueError("Missing MCP credential")
        return cls(p, ZoneInfo(raw.get("timezone", "Asia/Kolkata")), m, token)
