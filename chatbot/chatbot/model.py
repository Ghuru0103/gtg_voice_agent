from __future__ import annotations
import json, os
import httpx

class ModelError(Exception): pass

class LocalModel:
    def __init__(self, config: dict):
        self.config=config
        key=os.environ.get(config.get("api_key_env",""),"")
        self.http=httpx.AsyncClient(headers={"Authorization":"Bearer "+key} if key else {},
                                    timeout=config.get("timeout",45),follow_redirects=False,trust_env=False)

    async def close(self): await self.http.aclose()

    async def chat(self,messages,tools=None):
        c=self.config
        payload={"model":c["model"],"messages":messages,"stream":False}
        if tools:
            payload["tools"]=tools
        if c["kind"]=="ollama":
            endpoint=c["url"]+"/api/chat"
            payload.update({"think":False,"options":{"temperature":0.1,"num_ctx":c["context"],
            "num_predict":c["max_tokens"]},"keep_alive":"15m"})
        else:
            endpoint=c["url"]+"/chat/completions"
            payload.update({"temperature":0.1,"max_tokens":c["max_tokens"]})
            if tools: payload["tool_choice"]="auto"
        try:
            async with self.http.stream("POST",endpoint,json=payload) as response:
                response.raise_for_status()
                body=bytearray()
                async for chunk in response.aiter_bytes():
                    body.extend(chunk)
                    if len(body)>200_000: raise ModelError("Model response too large.")
                obj=json.loads(body)
            msg=obj.get("message") if c["kind"]=="ollama" else obj["choices"][0]["message"]
            if not isinstance(msg,dict): raise ValueError()
            return msg
        except (httpx.HTTPError,KeyError,IndexError,TypeError,ValueError):
            raise ModelError("Model unavailable or unsupported tool calls. Check provider/model; exact commands remain available.") from None
