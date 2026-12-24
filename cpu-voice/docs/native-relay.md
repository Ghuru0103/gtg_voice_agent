# Reuse the existing GTG Android client

The original repository already contains the Android 12+ app, TLS WebSocket relay and APK at `releases/GTGVoice-0.1.0.apk`. The additive CPU voice agent includes a compatible private relay client in `agent/native_relay.py`, rather than replacing or releasing the APK.

The existing relay protocol (`/v1/voice/agent/{id}`, separately scoped agent bearer token, `waiting` / `ready`, 16-kHz mono PCM frames of 640 bytes) is reused. The adapter performs energy-based turn detection, persistent local ASR/LLM/TTS, 24 kHz to 16 kHz conversion and paced output. It does not touch the original app, relay's SQLite file or enrollment state. It has no SIM interface.

1. Follow the original repository [operations sheet](https://github.com/Ghuru0103/gtg_voice_agent/blob/main/docs/OPERATIONS.md) to build and privately run the TLS relay, enroll an explicitly authorized device and provide scoped keys via private channels. Existing relay's 60-second trial-session and 15-second peer window remain unchanged.
2. Configure models as in [models.md](models.md), and start the local Ollama or llama.cpp process.
3. From `cpu-voice/`, set `GTG_AGENT_URL=wss://localhost:8787/v1/voice/agent/<enrolled-device>`, `GTG_AGENT_TOKEN` from enrollment, optionally `GTG_AGENT_CA` (trusted CA certificate), and `GTG_VOICE_LANGUAGE=ta` (or en/auto). Start `python -m agent.native_relay`. Set the separate scoped Android device token in the existing APK and connect within the pairing window.
4. A paired phone is not a verified human identity; MCP is disabled by default for this relay. Allow only independently reviewed public read tools in a dedicated deployment if enabling `ALLOW_PHONE_PUBLIC_MCP=1`.
5. The original relay/client must be tested on your device with its TLS setup. Automated unit checks verify audio frame, PCM conversion and loopback WSS credential validation; no real Android session, relay deployment or SIM call has been tested with the new model adapter. The browser client is the cross-platform alternative.
