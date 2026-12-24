"""No AI or speech pretence. Deterministic fixture model for testing orchestration."""
import json
class DemoModels:
    def health(self):
        return {"ready":False,"mode":"demo","detail":"Text and MCP integration test only; no ASR/TTS/LLM inference."}
    def chat(self,messages,tools=None):
        ta = "Reply in spoken Tamil" in messages[0]["content"]
        if messages[-1]["role"]=="tool":
            d=messages[-1]["content"]
            if "demo_status" in d and '"open"' in d:
                return {"content":"டெமோ சேவை இப்போ திறந்திருக்கு." if ta else "The demo service is open."}
            return {"content":"டெமோ தகவல் கிடைக்கல." if ta else "Demo data unavailable."}
        text=messages[-1]["content"]
        if tools and any(w in text.lower() for w in ("status","open","நிலை","திற")):
            n=next((t["function"]["name"] for t in tools if t["function"]["name"].endswith("__status")),None)
            if n: return {"tool_calls":[{"id":"demo_call","function":{"name":n,"arguments":"{}"}}]}
        return {"content":"வணக்கம்! இது ஒரு டெமோ. எப்படி உதவட்டும்?" if ta else "Hello! This is a demo. How can I help?"}
    def transcribe(self,*args): raise RuntimeError("Demo mode does not transcribe")
    def speak(self,*args): raise RuntimeError("Demo mode does not synthesize")
