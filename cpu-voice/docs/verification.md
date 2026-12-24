# Development verification (CPU cloud, Dec 25, 2026 IST)

This report distinguishes working software from model quality and real-device/carrier tests.

## Automated application tests

- 25 application/integration tests passed (auth, request validation, text, real MCP stdio, explicit JSON-RPC HTTP and actual SDK Streamable HTTP, fixed scope, unknown/unsafe tools, Tamil deterministic exact tool alias, hallucination guard, reset, native relay frame validation and resampling).
- 10 Asterisk AudioSocket bridge tests passed, including framed streams, bounded VAD, local mock HTTP API, failure and concurrent handling. No actual telephone call or Asterisk deployment.
- Real Chromium browser smoke at 360×800, 800×360, 768×1024 and 1366×768 passed connection, Tamil typed response, English actual fictional MCP status, session reset, no page errors or horizontal overflow. Demo is deterministic, not speech recognition/LLM proof. Microphone hardware not tested on these virtual viewports.

## Local models

CPU cloud instance, AMD EPYC 7763, 4 inference threads, Qwen GGUF 2K context, no GPU. Latency varies with load; do not extrapolate to user's ThinkPad or phone.

- Verified pinned assets (SHA-256 or Git blob hash) for Faster Whisper base multilingual, IndicConformer Tamil CTC int8, Qwen3-1.7B Q4_K_M, Agaram 2.5B v2 Q4_K_M and Mithi v1 Edge. TTS runtime CPU wheel pinned due compatibility issues, not downloaded during normal startup. Actual model execution tested locally.
- Base Whisper Tamil on 3 real Tamil read-speech samples was unacceptable (word error rates 104.8%, 600%, 95.8%, including repeated hallucinated tokens). This is why explicit Tamil mode defaults to specialized ASR instead. English and auto remain separate, not evaluated for real speech here.
- [FLEURS](https://huggingface.co/datasets/google/fleurs), Conneau et al., 2022, CC BY 4.0, Tamil dev recordings were hash-verified against the upstream archive, converted to PCM16 mono 16kHz, used only for local tests, not included. The same 3 distinct audio samples with IndicConformer Tamil INT8 CTC:
  | Sample id | Duration | WER | CER | Inference time (model load excluded) |
  |---|---:|---:|---:|---:|
  | 15709221279419163278.wav | 14.24s | 9.5% | 1.7% | 2.10s |
  | 1136908823578381036.wav | 5.46s | 20.0% | 2.7% | 0.56s |
  | 16206839048843919787.wav | 20.58s | 37.5% | 6.2% | 2.63s |
  Load 1.88s. Tamil word spacing affects WER; these are three selected read speech samples, not an independent benchmark, not spontaneous dialect speech. Background noise, phone codecs, speaker accents and Tamil/English code-switching remain unverified.
- Faster Whisper silence checked at 8, 16, 48 kHz: no transcript; Tamil dedicated ASR silence gate.
- Verified real Mithi local synthesis in memory: Tamil 2.125s WAV / 11.826s cold; code-mixed Tamil+English 2.075s WAV / 1.438s warm; English 2.0s WAV / 1.743s warm. Valid mono PCM16 24kHz, nonzero signal; native listening and naturalness not assessed.
- Qwen direct CPU example generated awkward Tamil (9.49s, 110 completion tokens); generated valid structured tool call (14.54s). Real application text endpoint: Tamil greeting 22.1s and awkward output, English synthetic service status 11.5s with actual MCP tool result, Tamil status 6.3s hallucinated without tool. This was a finding, not a pass; implemented exact bilingual aliases grounded in MCP and live-data guard that refuses status answer without tool. Later verified pass of those deterministic routes.
- Agaram Tamil-first Q4 example generated a far more colloquial answer (3.665s, 28 tokens). Native raw ChatML tool format produced valid JSON function call in 5.399s and a correctly grounded answer after synthetic tool result in 7.745s; standard OpenAI-wrapped tool schema did not work reliably. Actual model adapter native tool call took 6.424s, grounded follow-up 2.778s, casual Tamil response 4.212s, English 2.884s. Adapter parser unit tests reject duplicate/unknown/malformed data and control delimiter injection. More benchmarks required; quality is not universally established.

## End-to-end real voice and model-directed MCP

A single CPU process with real local models, the bundled API, and a separate llama.cpp Agaram server was exercised:
- All configured model health checks reported ready.
- A real Tamil greeting via text API produced colloquial conversational Tamil in 11.366s under load.
- Exact Tamil synthetic status query fetched real local MCP data and produced spoken WAV; first TTS cold load plus answer 15.188s (conversation 1.127s, speech 14.061s).
- Non-exact Tamil status question produced a model-directed tool call, but the first model summary contradicted the retrieved status. Added an operator-defined direct reply-template path even for model-selected tools. Regression tests passed and the real retest returned the exact correct Tamil status (11.565s); direct exact alias returned the same verified status in 886ms without TTS. Untemplated LLM summaries still require validation.
- Full speech pipeline: a 5.46s CC-BY FLEURS read-speech sample was submitted as PCM WAV to the actual voice endpoint. IndicConformer recognized the sentence with spacing differences, Agaram returned a Tamil conversational clarification, and Mithi produced a valid 10s 24kHz WAV entirely in memory. ASR 2.269s, conversation 3.619s, TTS 6.172s, total 12.060s from request arrival (not including caller speaking time). This verifies integration, not human listening quality or conversational latency target.

## Deployment status

- Source and assets are reproducible; model weights and engine binaries are downloaded separately. Existing Android APK and relay untouched; compatible adapter unit-tested, not deployed or paired. Browser mobile layout tested, physical devices/Windows runtime not tested.
- No production live GTG credentials used, no real customer records read or written. Actual MCP protocol tested with isolated fictional data, exact connector endpoint/key must be configured privately.
- No preferred-number live SIM/PSTN/SIP calls made. Voice over internet can be free at AI software level; carrier service, hardware, operator consent and applicable regulations are separate.
- Neither a general one-second response nor human-level natural Tamil can be promised. For production, native listener assessment, conversation/phone-codec tests, full security review and target-device latency measurements are still required.
