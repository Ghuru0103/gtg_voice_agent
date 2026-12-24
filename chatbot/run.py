import os
import uvicorn

if __name__=="__main__":
    # One operator; session/proposal storage is in-process. Use TLS reverse proxy for LAN.
    uvicorn.run("chatbot.app:create_app", factory=True,
                host=os.environ.get("CHATBOT_BIND","127.0.0.1"),
                port=int(os.environ.get("CHATBOT_PORT","8091")),
                workers=1,access_log=False,log_level="warning")
