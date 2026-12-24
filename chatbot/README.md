# GTG MCP Chatbot

An independent, CPU-first text agent. English and Tamil conversation through a local Ollama model, with deterministic shortcuts for frequent CRM/task actions. Browser UI works on mobile and desktop; backend on Linux, Windows or a server. No mandatory paid API, database, GPU, or proprietary SaaS. Model quality and latency depend on chosen model and hardware.

## Quick start (synthetic demo)

Python 3.11+ and [Ollama](https://ollama.com/download). Windows uses the same Python scripts. From this directory:

```sh
python -m venv .venv
# Linux/macOS
source .venv/bin/activate
# Windows PowerShell instead: .venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
ollama pull qwen3:0.6b
```

Start `ollama serve` if Ollama is not already running. In one terminal with the venv activated:
```sh
python scripts/demo_mcp.py
```

In a second terminal:
```sh
# Linux/macOS
export CHATBOT_CONFIG=config.demo.json
export CHATBOT_TOKEN="$(python -c 'import secrets;print(secrets.token_urlsafe(32))')"
# Keep the token privately; enter it in the browser.
python run.py
```

PowerShell equivalents: `$env:CHATBOT_CONFIG="config.demo.json"`; `$env:CHATBOT_TOKEN=(python -c "import secrets;print(secrets.token_urlsafe(32))")`; `python run.py`. Use Python virtual environment for both terminals.

Open **http://127.0.0.1:8091** and enter that access token. Demo MCP uses synthetic in-memory records only and resets on restart. Exact quick commands work even when Ollama is stopped.

- `list leads`, `list calendar today`, `list follow-ups`, `list tasks`, `பணிகள்`, `வணக்கம்`
- `create lead | Demo Name | 1234567890 | WhatsApp | Other | 2027-01-15`
- `schedule follow-up | Demo Name | 2027-01-15T14:30 | 2027-01-16 | Call back requested`
- `schedule task | Review demo quote | 2027-01-16T09:00` (demo or configured task MCP)
- Review exact scope and arguments, then **Confirm** or **Cancel**. New messages replace pending proposals. A confirmed operation is consumed exactly once in this process; a lost network response is uncertain, so check records before manually repeating.
- Use naturally worded Tamil or English questions for the LLM path. It may ask for missing fields. Only one selected MCP operation per turn. Tool results are shown, not passed to the LLM for a second generation. No arbitrary MCP chains.

## Connect real MCP

Copy `config.example.json` to `config.local.json` and edit privately; do not commit it. Set your own HTTPS MCP endpoint, fixed positive authorized account/branch and allowlist (sample IDs are placeholders). Set the actual credential in a process environment variable, never in JSON or the browser:

```sh
cp config.example.json config.local.json
export CHATBOT_CONFIG=config.local.json
read -rs GTG_MCP_API_KEY; export GTG_MCP_API_KEY
python run.py
```

Use `headers_env` to map an HTTP header to an environment variable; e.g. `{"x-mcp-api-key":"GTG_MCP_API_KEY"}` or `{"Authorization":"GTG_SESSION_TOKEN"}` (adds Bearer unless present). The sample uses `jsonrpc` for ordinary JSON POST initialize / notifications/initialized / tools/list / tools/call. Standard MCP Streamable HTTP (including SSE) is available with `"transport":"streamable_http"`. The operator supplies the endpoint and exact tool allowlist. Configuration is not accepted from chat messages.

The GTG-style connector supports leads, calls, follow-ups, calendar events; its calendar is not a universal task tracker. For another MCP server exposing arbitrary tasks, allowlist its tools and map `"tasks_list":"server_list_tool"`, `"task_create":"server_create_tool"` only when their schemas match the fast-path fields `day` and `title,due`. Otherwise use natural-language tool schemas. `tasks_list` intentionally returns "not mapped" in the GTG example. Discovery is cached for 60 seconds; each operation still invokes the remote service, which must enforce permissions and tenant isolation. No real MCP credentials or customer records are included and no live writes were tested.

## CPU model and speed

- Ollama `qwen3:0.6b` is the low-memory default. Ollama normally ships compressed GGUF variants; confirm exact installed quantization using `ollama show qwen3:0.6b`. Test `qwen3:1.7b` or `qwen3:4b` if Tamil answer/tool quality is insufficient. [Official model library](https://ollama.com/library/qwen3).
- No model calls on exact quick commands; only MCP I/O and validation. Ordinary conversation skips MCP discovery and tool-schema prompt expansion. Ollama path uses 2048 context, 256 token cap, low temperature, disables thinking, keeps the model warm for 15 minutes. Natural language and tool planning can exceed one second, especially cold CPU inference or network MCP; there is no honest all-request sub-second guarantee. Don't use 0.6B for high-stakes answers without evaluating it.
- For other providers, configure `"kind":"openai-compatible"`, `"url":"https://provider.example/v1"`, `"model":"model-id"`, `"api_key_env":"PROVIDER_API_KEY"`. To use local llama.cpp, point it to `http://127.0.0.1:8081/v1` with the model alias and enable tool-compatible chat template. Remote providers may cost money and receive message content; choose local for privacy and free inference. No remote provider is enabled by default.
- [Ollama chat API](https://docs.ollama.com/api/chat) and [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk).

## Optional Tamil-first local model

For Tamil free-form conversation, [Agaram 2.5B Instruct v2 Q4_K_M](https://huggingface.co/dsashwin/agaram-2.5b-instruct-v2-gguf) is an Apache-2.0, approximately 1.56 GB quantized model, separate from this source bundle. Its model card documents Ollama imports and llama.cpp ChatML support; the latter was tested on CPU by this project's model team. Use a recent llama.cpp build supporting the qwen35 tokenizer. Download only from the identified model repository, verify its published SHA256SUMS, and retain LICENSE/NOTICE.

```sh
llama-server -m agaram-2.5b-instruct-v2-Q4_K_M.gguf --alias agaram-tamil --host 127.0.0.1 --port 8081 -ngl 0 -t 4 -c 2048 -np 1 --jinja --reasoning off
```

Use this provider configuration in the chatbot configuration; preserve the existing MCP settings:

```json
{
  "kind": "openai-compatible",
  "url": "http://127.0.0.1:8081/v1",
  "model": "agaram-tamil",
  "context": 2048,
  "max_tokens": 128,
  "timeout": 90,
  "tool_calling": false
}
```

The model card also documents `ollama run hf.co/dsashwin/agaram-2.5b-instruct-v2-gguf:Q4_K_M`; this integration was not runtime-tested here. Ollama users can set kind to `ollama`, URL to the loopback Ollama endpoint, and model to that Ollama tag. Keep `tool_calling: false`: native OpenAI-format tool calling on compact Agaram was not reliable in evaluation. Deterministic quick commands still support real MCP reads and confirmed writes. Free-form Tamil text remains available; model-directed MCP actions are intentionally disabled with that setting. No one-second arbitrary LLM latency guarantee.

## Security boundaries

Single operator / one configured tenant, one process. Bearer token ≥32 characters, no browser storage, no access-token URL, no application telemetry. Explicit mode allowlist; forced scope fields, schema validation, size bound and no extra properties; deny unknown tools; MCP secrets are server-side. Fixed operator URLs; non-loopback HTTP forbidden; redirects disabled for both transports. Write confirmation is session-bound, one-time and expires in five minutes. Output rendered as text, not HTML. No intentional disk persistence of session messages or records. API limits four simultaneous operations, expires sessions after an hour, caps request/result size, and app default binds only loopback. Do not run directly on the public internet.

For mobile over LAN, serve behind HTTPS reverse proxy with trusted certificate, strong randomized operator token, firewall, access controls and rate limits; set `CHATBOT_BIND` only if needed for that deployment. Phone is a browser client, not an on-device bundled model. For public multi-user production add identity provider, per-user credentials/tenant isolation, durable encrypted idempotency/auditing, secret rotation, rate limiting, and proper TLS; a shared token is **not** production multi-tenant authorization. MCP server must independently reject unauthorized writes and scopes. Use read-only tool configuration first. Cloud provider/tool responses and free-text user input may contain adversarial instructions; the model may be wrong, so separately review all write proposals and real records. The remote service bears ultimate authorization.

## Tests and benchmarks

```sh
python -m unittest discover -s tests -v
# Run both demo servers first; never benchmark writes against production
python scripts/benchmark.py
python scripts/benchmark.py --model
PYTHONPATH=. python scripts/test_streamable_http.py  # Linux/macOS SDK smoke
# Optional UI smoke:
python -m pip install playwright
python -m playwright install chromium
python scripts/browser_smoke.py
```

Tests use synthetic in-memory fixtures. Model-response tests mock a provider unless explicitly running the model benchmark. Record actual latency and verify Tamil comprehension/wording with native speakers on your own target CPU. Never take a mocked benchmark as a real LLM performance result.
