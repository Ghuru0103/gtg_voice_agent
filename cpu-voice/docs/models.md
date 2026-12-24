# CPU-only models: Tamil and English

The application never automatically pulls model weights, contacts a paid model service, or downloads executable code during ordinary startup. Model setup requires an explicit command and internet access once. After preparation, the speech and text inference stack can run without internet; an optional connected MCP may still require network access.

| Stage | Default | License | Approximate model files |
| --- | --- | --- | --- |
| Tamil ASR | IndicConformer Tamil 120M CTC, INT8 ONNX (community quantization via sherpa-onnx) | MIT model / Apache-2.0 runtime | 138 MB |
| English / auto ASR | Systran faster-whisper multilingual **base** (CTranslate2, CPU int8) | MIT model and runtime | 148 MB |
| Local language model | Agaram 2.5B Instruct v2 Q4_K_M via llama.cpp, Tamil-focused | Apache-2.0 weights; llama.cpp MIT | 1,560 MB |
| Optional LLM fallback | Qwen3-1.7B Q4_K_M (llama.cpp or local Ollama) | Apache-2.0 weights | 1,282 MB (not included in default total) |
| Speech synthesis | Mithi v1 Edge, Tamil and English voices (compressed weights; PyTorch CPU inference) | Apache-2.0 | 46 MB |
| Total | Excluding Python/engine dependencies | | About 1.61 GB with Qwen; about 1.89 GB with Agaram |

Use an existing computer with approximately 8 GB RAM or more for initial testing; 16 GB is a more comfortable development target. These are estimates, not device benchmark results. PyTorch CPU wheels, downloaded runtimes, temporary installation space and OS overhead require extra disk space. One model file size is not a RAM estimate. Mithi decompresses weights for inference. On CPU-only small servers and phones, latency varies greatly. Do not advertise real-time or human-level Tamil until measured.

## 1. Install optional models

Use Python 3.12 in a virtual environment (tested). Other Python versions are not verified. This lives beside the app's ordinary server dependencies.

Linux (x86_64) and Windows:

```shell
python -m pip install --upgrade pip
python -m pip install torch==2.10.0 --index-url https://download.pytorch.org/whl/cpu
python -m pip install -r requirements-models.txt
python -m spacy download en_core_web_sm
python scripts/setup_models.py --list
python scripts/setup_models.py
```

On an ARM server or unsupported CPU architecture, first confirm the official PyTorch CPU wheel and CTranslate2 packages are available for that architecture. Do not install CUDA just to get this app working. If any Python package has no supported wheel, use a supported Linux/x86_64 or Windows/x86_64 host and connect the phone's browser to the server. For the Microsoft Windows ARM and Android native builds, these Python runtime steps are not verified.

CPU-only PyTorch 2.10.0 is pinned because the newer 2.16 build removed an API used by a spaCy dependency.

The setup script accepts subsets, e.g. `python scripts/setup_models.py asr tamil-asr tts`; optional Qwen is selected with `python scripts/setup_models.py llm`, or an alternate storage directory, e.g. `python scripts/setup_models.py --model-dir /srv/models`. Set `MODEL_DIR` to the same directory before running the app. It pins the Hugging Face revisions, checks expected sizes and published LFS SHA-256 / Git blob identifiers, validates an inspected SHA-256 for Mithi's Python source, and will not replace mismatched existing files. It never executes downloaded files. Safe reruns skip verified files.

Mithi embeds its local implementation in `run.py`, including a Python import loader. The pinned source was reviewed for import, execution, networking and model-loading paths; it uses the embedded Python module dictionary and local safetensors. The application rejects a different run.py hash. This is not an independent code-security audit: review licensing, publisher and source again before deploying on a production machine.

## 2. Start one local LLM runtime

### Option A (default): llama.cpp

Obtain the CPU release for your OS from [llama.cpp releases](https://github.com/ggml-org/llama.cpp/releases), or follow its [build instructions](https://github.com/ggml-org/llama.cpp/blob/master/docs/build.md). Run from the project root:

```shell
llama-server -m models/agaram/agaram-2.5b-instruct-v2-Q4_K_M.gguf --alias agaram-local --host 127.0.0.1 --port 8081 -ngl 0 -t 4 -c 2048 -np 1 --jinja --reasoning off
```

For Windows use PowerShell and the path to `llama-server.exe`. The tested Linux build was b13697; use a current release supporting the qwen35 tokenizer, native completion, and Jinja. Set the app environment `LLM_MODEL=agaram-local`. Do not expose the model server outside loopback.

Keep the model server running in its own terminal. Verify `GET http://127.0.0.1:8081/v1/models` returns the identifier `agaram-local`. Agaram uses its published native ChatML prompt with unwrapped tool schemas (a generic OpenAI-wrapped tool prompt was less reliable). The adapter escapes control delimiters in caller/tool text, rejects malformed, duplicate, unknown, or mixed-content tool JSON, and normalizes valid calls to OpenAI message objects. It does not execute functions itself. The application layer separately verifies the schema, authorization and arguments.

**Optional Qwen fallback:**

```shell
python scripts/setup_models.py llm
llama-server -m models/qwen3/Qwen3-1.7B-Q4_K_M.gguf --alias qwen3-local --host 127.0.0.1 --port 8081 -ngl 0 -t 4 -c 2048 -np 1 --jinja --reasoning off
```

Set `LLM_MODEL=qwen3-local` for this option. It uses the standard OpenAI-compatible chat endpoint. Qwen was significantly less conversational in the tested Tamil sample.

### Option B: existing Ollama with Qwen fallback (not runtime-tested)

[Install Ollama](https://ollama.com/download) if needed. Set `OLLAMA_NO_CLOUD=1` on the **Ollama server process** before starting it (see [Ollama FAQ](https://docs.ollama.com/faq)); do not sign into the cloud or use a cloud model. Download the optional Qwen weights with `python scripts/setup_models.py llm`. Import that already downloaded GGUF, using a text file named `Modelfile` in the project root:

```text
FROM ./models/qwen3/Qwen3-1.7B-Q4_K_M.gguf
PARAMETER num_ctx 2048
PARAMETER temperature 0.4
```

```shell
ollama create qwen3-local -f Modelfile
ollama list
```

Set the app's `LLM_PROVIDER=ollama`, `LLM_MODEL=qwen3-local` and `LLM_BASE_URL=http://127.0.0.1:11434`. Agaram native tool rendering is verified with llama.cpp only; do not assume Ollama is equivalent. The adapter calls native /api/chat with `think:false`, CPU options and explicit function schemas. It rejects cloud model names, missing models, and remote model metadata where supplied. Keep Ollama's cloud-disabled setting enabled: a local HTTP address alone does not establish offline processing. The [Ollama chat API](https://docs.ollama.com/api/chat) documents native tool support.

## 3. Runtime environment variables

All configuration values are environment variables read at app startup.

| Variable | Default / description |
| --- | --- |
| MODEL_DIR | `models/` relative to app; set absolute path for a custom model folder |
| ASR_TAMIL_ENGINE | `indicconformer` default or explicit `whisper` fallback |
| ASR_TAMIL_MODEL_PATH | `<MODEL_DIR>/indicconformer-ta`, verified Tamil ONNX model + tokens |
| ASR_MODEL_PATH | `<MODEL_DIR>/whisper-base`, English/auto local folder (no Hub model string) |
| TTS_MODEL_PATH | `<MODEL_DIR>/mithi-v1-edge`, pinned source + local weights |
| CPU_THREADS | Four or available CPU count, whichever is lower |
| ASR_MAX_SECONDS | 60; valid range 1–120 |
| TTS_MAX_CHARS | 800; valid range 1–4000 |
| TTS_VOICE | charvi; alternatives vary with installed Mithi speaker list |
| LLM_PROVIDER | llama.cpp or ollama |
| LLM_BASE_URL | http://127.0.0.1:8081 for llama.cpp, :11434 for Ollama |
| LLM_MODEL | agaram-local for Tamil default; qwen3-local for fallback |
| LLM_TIMEOUT | 90 seconds |
| LLM_MAX_TOKENS | 160 per reply |
| LLM_TEMPERATURE | 0.4 for Qwen, 0 for an agaram model alias (override 0–2) |

LLM URLs are restricted to loopback, without credential URLs, proxy forwarding or redirects. Keep both models and web agent on the same machine for inference. App architecture can expose the agent UI with authenticated HTTPS on another device, but don't expose the unauthenticated local model server.

ASR expects valid PCM RIFF/WAV, 8–48 kHz, one or two channels; browser recorder conversion to PCM WAV is handled by the application. Tamil-first callers should use `ta` (dedicated IndicConformer CTC by default); English callers use `en`; `auto` lets Whisper choose per audio segment. Tamil-only CTC does not reliably recognize English code-mixing; use auto or explicit `ASR_TAMIL_ENGINE=whisper` if needed, noting base Whisper performed poorly on our Tamil read-speech tests. Auto language detection is not a guarantee of mixed-language accuracy. Speech input is decoded directly to float32 with high-quality SoXR resampling; this avoids PyAV API incompatibilities on newer versions. Speech output is mono PCM16 WAV at 24 kHz. Speech and language models stay loaded and are serialized per model to control resource consumption. `health()` is a configuration/connectivity check; it does not benchmark recognition, synthesis or inference.

## 4. Optimization and deployment limits

Q4_K_M is an existing, balanced four-bit quantization instead of training a new model on a GPU. For optional Qwen, compared with the original F16 file (4.07 GB), the Q4_K_M file is 1.28 GB, about 69% smaller on disk. Agaram Q4_K_M is 1.56 GB compared with its publisher's 2.69 GB Q8_0 variant. See [GGUF files](https://huggingface.co/ggml-org/Qwen3-1.7B-GGUF/tree/main). This does not establish 69% less RAM or a particular speedup. `llama.cpp` has quantization and inference tooling; Microsoft Magentic UI is not a model quantizer. If “Magnetic” refers to a different repository, review its exact link before integrating it.

Keep the context around 2K, cap the response length, prefer short conversational utterances, VAD, and avoid long prompts. A compact 1.7B–2.5B model may struggle with Tamil dialects, code-switching, property names and function schemas. Do not assume model tool answers are factual. Separate validated MCP tool execution from text generation; only answer product details from trusted retrieved records. Ask callers to repeat or confirm identifiers, currency, prices, contact details and dates when uncertain.

Android can use the responsive browser client connected to the CPU server. [llama.cpp Android docs](https://github.com/ggml-org/llama.cpp/blob/master/docs/android.md) describe Termux, JNI and native app options, but the full Python ASR/TTS stack on Android is not an APK or a verified offline mobile package. Windows/Linux server runtime uses the same Python source. Ordinary phone call audio capture, routing and carrier cost are separate from AI inference.

## 5. Sources and licensing

- [AI4Bharat IndicConformer Tamil](https://huggingface.co/ai4bharat/indicconformer_stt_ta_hybrid_ctc_rnnt_large) MIT; [community INT8 CTC conversion](https://huggingface.co/csndhanasekar/sherpa-onnx-indicconformer-ta-int8) and [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx). We pin and verify downloaded data files. Three FLEURS Tamil read-speech samples showed markedly better recognition than base Whisper, but do not establish conversational or noisy-call accuracy.
- [Murai Labs Tamil-first Agaram](https://huggingface.co/murai-labs/agaram-2.5b-instruct), [dsashwin post-trained v2](https://huggingface.co/dsashwin/agaram-2.5b-instruct-v2) and [CPU GGUF](https://huggingface.co/dsashwin/agaram-2.5b-instruct-v2-gguf), Apache-2.0. Retain NOTICE and LICENSE; the model publisher notes Q4_K_M can drop arguments or repeat words.
- [OpenAI Whisper MIT code and weights](https://github.com/openai/whisper), [faster-whisper MIT implementation](https://github.com/SYSTRAN/faster-whisper), [converted multilingual base model](https://huggingface.co/Systran/faster-whisper-base).
- [Qwen3 base model](https://huggingface.co/Qwen/Qwen3-1.7B), [Apache-2.0 license](https://huggingface.co/Qwen/Qwen3-1.7B/blob/main/LICENSE), [quantized GGUF](https://huggingface.co/ggml-org/Qwen3-1.7B-GGUF), [llama.cpp](https://github.com/ggml-org/llama.cpp).
- [Mithi v1 Edge](https://huggingface.co/Oomni/mithi-v1-edge): Apache-2.0; acknowledge Maya2-native, Kokoro-82M, indic-bert, misaki and espeak-ng per model documentation. Keep model license and attribution alongside weights. The publisher notes simpler intonation, occasional pronunciation problems, and no published listening study; the setup does not establish naturalness. No cloned voices are needed or used.
- Meta MMS Tamil TTS is CC-BY-NC and therefore not a suitable commercial default.

The model bundle downloads weights separately from the distributed application source. Preserve upstream model notices and installed software licenses; assess your distribution's obligations before shipping modified runtimes or repackaged third-party code.
