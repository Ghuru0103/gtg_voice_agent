# GTG CPU Voice Agent · Tamil first

An additive, general-purpose voice assistant. It does not assume a real-estate, CRM, or other product domain. Connect your own MCP service to supply product knowledge. **No paid model API, GPU, or vendor API key is required for the local AI pipeline.**

This is a portable source bundle for Linux/Windows/server, with a mobile-responsive web client. It is **not** a ready Android APK or a fully offline Android runtime, not a native SIM-calling app, and not a production-certified phone service.

## Architecture

```
Browser microphone (PCM WAV)       Authorized on-prem PBX / AudioSocket bridge
             |                                   |
             +--------- authenticated HTTP ------+
                               |
                       CPU speech recognition
                    IndicConformer Tamil / Whisper English-auto
                               |
                  Tamil-first short conversation prompt
                   Agaram 2.5B Q4_K_M / llama.cpp (Qwen/Ollama optional)
                               |
               MCP discovery → reviewed allowlist → schema validation
               stdio / Streamable HTTP / JSON-RPC; fixed scope; bounded read data
                               |
                    Mithi Edge · Tamil / English
                         local CPU WAV output
```

No audio is synthesized in the demo; it is a deterministic integration test, not an AI demonstration. The real runtime uses installed local ASR, LLM and TTS. Exact reviewed Tamil/English MCP command aliases can bypass LLM inference and format structured results directly; ambiguous free-form questions use the local LLM. When an operator-defined result template exists, even a model-selected tool answer uses that authoritative template rather than letting a small model reinterpret the data. A turn has ASR + conversation/MCP + TTS timings. It is sequential and turn-based, not full-duplex WebRTC; barge-in and true streaming speech are future work.

### 1. Quick integration demo (no model weights)

Use Python 3.10–3.12, in this directory.

**Linux/macOS**
```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m scripts.run --demo
```

**Windows PowerShell**
```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m scripts.run --demo
```

Open http://127.0.0.1:8765, paste the one-time access token printed in your terminal. Select Tamil, send **வணக்கம்**; select English, type **status**. Status calls the actual local example MCP server via stdio, using entirely fictional data. The microphone is unavailable intentionally in demo mode.

### 2. Real models

See [CPU model installation](docs/models.md). Install the model dependencies, run the explicit verified model download script, start llama.cpp or Ollama, then run:

```sh
python -m scripts.run
```

Paste the new token. The connection badge reports runtime/configuration readiness. Choose Tamil (default), then tap the microphone, speak a short question and tap again to send. Optional English and auto-language detection. You can type a question too. The first model inference may be slow because weights are loaded lazily. Keep the server and local models running for warm requests.

**Expected:** no inference usage fees; one-time model downloads ~1.6–1.9 GB plus dependencies (one LLM); electricity/storage/network are not magically free. Do not promise one-second responses. Actual speed and natural spoken Tamil quality depend on model, CPU, audio conditions and dialect; evaluate with native Tamil speakers before production.

### 3. Connect an arbitrary MCP

Copy `mcp.example.json` to `mcp.local.json`. The file is an operator-only configuration, never user-supplied. Set an environment variable containing an actual MCP key, then launch with the config path.

```sh
export MCP_CONFIG=mcp.local.json
read -rs PRODUCT_MCP_API_KEY
export PRODUCT_MCP_API_KEY
python -m scripts.run
```

For PowerShell, use a secret-management mechanism or set environment variables in the session without putting values into version control; `$env:MCP_CONFIG = "mcp.local.json"`.

- `name` namespaces a server's tools.
- `transport`: `stdio` with a trusted local command/argument array (see demo), `http` using Streamable HTTP, or `jsonrpc` for the older plain POST JSON-RPC 2025-03-26 endpoint. HTTPS is required except an explicit loopback server.
- `headers_from`: map header names to environment-variable names, e.g. `x-mcp-api-key`. Credentials never go into LLM messages.
- `allow_tools`: **only operator-reviewed read-only tools**, each with `read_only: true`, reviewed `description`, an exact list of `allowed_args`, and optional `fixed_args` for tenant/branch or public scope. Only declared tools discovered from the server are callable. Optional exact `aliases`, per-language `reply_templates` and `reply_values` (see `mcp.demo.json`) give a fast grounded path for parameterless or fully fixed-scope tools. Review every exposed field and map status values into natural speech. The retrieved JSON schema validates caller arguments and final merged arguments. Do not allow access to private user records from an unverified voice channel.
- Untrusted MCP result content is tagged as data; never grant capability to a tool merely because its name/description sounds safe. These limits mitigate, not eliminate, prompt injection. Tool output can contain sensitive data; independently review the server permission scope, identity policy and business disclosure rules.

For Grow Together, your configured endpoint is `https://app.grow-together.website/api/mcp`, with `x-mcp-api-key`. Set headers from your environment, never paste keys into client code. Example product config is intentionally generic and does not send a request to that endpoint until you explicitly configure it. Review tools/list on your own server; use the precise available names. A calendar or lead query would need fixed tenant/branch scope and appropriate authorization; do not enable these for unknown callers. The separate chatbot can support explicitly confirmed writes.

### 4. Mobile and server

The same web app works in modern browser viewports. For a remote phone, put the application behind HTTPS (trusted certificate) and a private/VPN or operator-authenticated reverse proxy. The local app binds only to loopback; never expose the LLM runtime port, and do not expose a shared bearer token in a link. Browser microphone capture requires a secure origin. Install/add to home screen where supported. Browser access still requires server connectivity. The UI does not persist tokens or conversation messages to localStorage or service-worker cache. The server keeps only short, in-memory, time-limited conversation context per random session; it does not record audio. Reverse proxies and MCP services have their own logs and retention policies.

Example Caddy reverse proxy on the same host, subject to your domain/TLS and access controls:

```caddy
voice.example.org {
    reverse_proxy 127.0.0.1:8765
}
```

This is a starting configuration, not production authentication, tenant isolation, rate limiting or public phone deployment. Do not open it to arbitrary users yet. Keep the app behind a trusted network and per-operator access controls, TLS, and proxy request/rate limits. On phones, native fully offline ASR/LLM/TTS would need separate platform-specific work and testing.

The existing GTG Android TLS relay/APK can also use this new model pipeline through the compatible private [native relay adapter](docs/native-relay.md). No new APK build or on-device verification is claimed.

### 5. Preferred phone number

See [optional Asterisk integration](telephony/README.md). The bundle includes a tested AudioSocket transport adapter for authorized, manually routed calls, **not a free mobile carrier**. Browser calls incur no per-minute AI provider fees; PSTN/SIP needs verified caller ID and an authorized provider or compatible, carrier-permitted private lab handset bridge. India commercial calling has consent, numbering and operator requirements. No autonomous dialing, contact-list calling or spoofing. No real SIM or SIP call has been performed.

### 6. Tests

```sh
python -m unittest discover -s tests -v
python -m unittest discover -s telephony -p 'test_*.py' -v
```

For the browser test, install Playwright and Chromium, start the demo with a chosen test bearer token, then run `python tests/browser_smoke.py` with the same `VOICE_AGENT_TOKEN`. See [verification](docs/verification.md).

See [security and production checklist](docs/security.md) and [models and licensing](docs/models.md). Model weights and upstream runtime binaries are downloaded separately, not included in this source distribution.
