# Verification

CPU cloud test, 2026-12-24 UTC. No real customer data, credentials or production writes.

- 19 unit/integration tests passed with Python 3.12, FastAPI 0.141.1, HTTPX 0.28.1 and MCP SDK 1.29.0, including allowlist, scope, validation, cancellation, replay/cross-session rejection, session/auth boundaries, Tamil routing, model provider request contract and synthetic MCP operations.
- Actual SDK Streamable HTTP discovery and scoped tool call against isolated FastMCP: passed.
- Actual JSON-RPC HTTP local demo, with 40 warmed exact "list tasks" turns: sample median server time 3.25 ms, p95 7.8 ms, median client wall time 6.05 ms, cold 40.7 ms. A busier run during CPU inference setup: median server 8.4 ms, p95 35.7 ms, cold 96.6 ms. These are synthetic local MCP results, **not** live GTG or model latency.
- Chromium actual browser smoke: 360×800 and 1280×800, auth, task list, write proposal cancellation, horizontal overflow check passed.
- Real CPU Qwen3-1.7B Q4_K_M via llama.cpp OpenAI-compatible server, 4 CPU threads, 2048 context, 60 output tokens, no GPU. After skipping tool discovery/prompt schemas for ordinary chat: English CRM response was relevant, 6.22 s; Tamil CRM question 11.47 s, but response was incomplete/poor. General conversational Tamil quality and sub-second model response are **not verified**. The 0.6B default Ollama runtime was tested via HTTP contract mock only; no Ollama binary/model was installed for this test. Quantized GGUF runtime was real, not simulated.
- No live GTG credentials, live GTG task creation, remote provider billing, physical mobile hardware, Windows installation, or public deployment verified.

## Tamil-first optional model follow-up

Added `provider.tool_calling:false`: 20 tests now pass; model-directed workflow actions are disabled in this mode while deterministic MCP reads and confirmed writes remain available. Tested actual Agaram 2.5B Instruct v2 Q4_K_M (~1.56 GB) on CPU via llama.cpp, 4 threads, 2048 context, 92 output-token cap, no GPU. English CRM question: relevant response 3.454 s. Tamil CRM question: coherent (formal Tamil rather than fully conversational) answer 5.272 s. Synthetic local MCP 40 warm requests: 2.1 ms median server time, 3.0 ms p95, 4.05 ms median wall; cold server 33.1 ms. No native Agaram OpenAI-format tool calling or Ollama runtime is claimed verified. Tamil fluency needs broader native-speaker testing; model generation is not guaranteed sub-second.
