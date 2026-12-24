"""CPU-only, offline-capable model adapters. No downloads occur at runtime."""
from __future__ import annotations

import copy
import hashlib
import importlib.util
import io
import ipaddress
import json
import os
import re
import threading
import uuid
import wave
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import (
    HTTPRedirectHandler, ProxyHandler, Request, build_opener,
)


class ModelError(RuntimeError):
    """Actionable model configuration or runtime failure."""


ROOT = Path(__file__).resolve().parent.parent
MITHI_CODE_SHA256 = "5147c3e72e0340c65dff0e148a8019c21dc4b94c5dd475ea42b4518534ed606d"
ASR_FILES = ("model.bin", "config.json", "tokenizer.json", "vocabulary.txt")
TTS_FILES = (
    "run.py", "config.json", "decoder.safetensors", "writer.safetensors",
    "voices.safetensors", "indic_encoder/config.json", "indic_encoder/model.safetensors",
    "indic_encoder/old2new.npy", "indic_encoder/spiece.model",
)


def _int_env(name: str, default: int, lo: int, hi: int) -> int:
    try:
        value = int(os.getenv(name, str(default)))
    except ValueError as exc:
        raise ModelError(f"{name} must be an integer") from exc
    if not lo <= value <= hi:
        raise ModelError(f"{name} must be between {lo} and {hi}")
    return value


def _language(value: str, allow_auto: bool) -> str:
    tag = str(value or ("auto" if allow_auto else "ta")).lower().replace("_", "-")
    result = tag.split("-")[0]
    if result not in (("ta", "en", "auto") if allow_auto else ("ta", "en")):
        raise ModelError("Language must be Tamil (ta), English (en)" + (" or auto" if allow_auto else ""))
    return result


def _missing(path: Path, files: tuple[str, ...]) -> list[str]:
    return [name for name in files if not (path / name).is_file()]


def _module_present(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except (ValueError, ImportError):
        return False


def _loopback_url(url: str) -> str:
    p = urlparse(url.strip())
    if p.scheme not in ("http", "https") or p.username or p.password or p.query or p.fragment:
        raise ModelError("LLM_BASE_URL must be an HTTP(S) loopback URL without credentials or query")
    try:
        local = p.hostname == "localhost" or ipaddress.ip_address(p.hostname or "").is_loopback
    except ValueError:
        local = False
    try:
        _ = p.port
    except ValueError as exc:
        raise ModelError("Invalid LLM server port") from exc
    if not local:
        raise ModelError("LLM_BASE_URL must point to a loopback address; cloud fallback is disabled")
    # Normalize /v1 for clients configuring the standard OpenAI-style base URL.
    path = p.path.rstrip("/")
    if path not in ("", "/v1"):
        raise ModelError("LLM_BASE_URL accepts only an empty path or /v1")
    authority = p.netloc
    if p.hostname == "localhost":
        authority = "127.0.0.1" + (f":{p.port}" if p.port is not None else "")
    return f"{p.scheme}://{authority}"


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ModelError("Local model server redirects are not allowed")


def _check_wav(wav: bytes, max_seconds: int) -> None:
    # Reject oversized inputs before parsing; permit common PCM widths/rates.
    if not isinstance(wav, bytes) or not 44 <= len(wav) <= 64 * 1024 * 1024:
        raise ModelError("Upload valid PCM WAV audio")
    try:
        with wave.open(io.BytesIO(wav), "rb") as f:
            channels, width, rate, frames = f.getnchannels(), f.getsampwidth(), f.getframerate(), f.getnframes()
            if channels not in (1, 2) or width not in (1, 2, 3, 4) or not 8000 <= rate <= 48000:
                raise ModelError("WAV must be mono/stereo PCM, 8–48 kHz")
            if frames <= 0 or frames > max_seconds * rate:
                raise ModelError(f"WAV must be between 0 and {max_seconds} seconds")
            if len(f.readframes(frames)) != frames * width * channels:
                raise ModelError("WAV contains truncated audio")
    except (wave.Error, EOFError, OverflowError) as exc:
        raise ModelError("Upload valid PCM WAV audio") from exc


def _wav_samples(wav: bytes):
    """Decode validated PCM into Whisper's mono 16-kHz float32 representation.

    Passing a NumPy array bypasses PyAV/FFmpeg version-dependent codec APIs.
    """
    import numpy as np

    with wave.open(io.BytesIO(wav), "rb") as f:
        channels, width, rate = f.getnchannels(), f.getsampwidth(), f.getframerate()
        data = f.readframes(f.getnframes())
    if width == 1:
        values = (np.frombuffer(data, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
    elif width == 2:
        values = np.frombuffer(data, dtype="<i2").astype(np.float32) / 32768.0
    elif width == 3:
        raw = np.frombuffer(data, dtype=np.uint8).reshape(-1, 3).astype(np.int32)
        signed = raw[:, 0] | (raw[:, 1] << 8) | (raw[:, 2] << 16)
        values = ((signed ^ 0x800000) - 0x800000).astype(np.float32) / 8388608.0
    else:
        values = np.frombuffer(data, dtype="<i4").astype(np.float32) / 2147483648.0
    if channels == 2:
        values = values.reshape(-1, 2).mean(axis=1)
    if rate != 16000:
        import soxr
        values = soxr.resample(values, rate, 16000, quality="HQ")
    return np.ascontiguousarray(values, dtype=np.float32)


def _assistant_message(message: dict) -> dict:
    """Return only user-facing assistant content and structured function calls."""
    if not isinstance(message, dict) or message.get("role", "assistant") != "assistant":
        raise ModelError("Local model returned an invalid assistant message")
    text = message.get("content") or ""
    if not isinstance(text, str):
        raise ModelError("Local model returned invalid text")
    # Never return or synthesize internal thinking text.
    text = re.sub(r"<think>[\s\S]*?</think>", "", text, flags=re.IGNORECASE)
    text = re.split(r"<think>", text, flags=re.IGNORECASE)[0].strip()
    if "</think>" in text.lower():
        text = re.split(r"</think>", text, flags=re.IGNORECASE)[-1].strip()
    out = {"role": "assistant", "content": text}
    calls = message.get("tool_calls")
    if calls:
        if not isinstance(calls, list) or len(calls) > 8:
            raise ModelError("Invalid tool calls from local model")
        normalized = []
        for call in calls:
            if not isinstance(call, dict) or not isinstance(call.get("function"), dict):
                raise ModelError("Invalid function call from local model")
            function = call["function"]
            name = function.get("name")
            arguments = function.get("arguments")
            if not isinstance(name, str) or not name or not isinstance(arguments, (dict, str)):
                raise ModelError("Invalid function name or arguments from local model")
            normalized.append({
                "id": call.get("id") or "call_" + uuid.uuid4().hex,
                "type": "function",
                "function": {
                    "name": name,
                    "arguments": arguments if isinstance(arguments, str) else json.dumps(arguments, ensure_ascii=False),
                },
            })
        out["tool_calls"] = normalized
    if not text and not out.get("tool_calls"):
        raise ModelError("Local model produced no answer; shorten the prompt or try a larger model")
    return out


_AGARAM_RESERVED = re.compile(r"<(?:\|[^|<>\s]{1,100}\||/?tool_(?:call|response)|/?think)>", re.IGNORECASE)


def _agaram_escape(value: str) -> str:
    """Prevent caller/tool content from introducing native ChatML delimiters."""
    return _AGARAM_RESERVED.sub(lambda match: match.group(0).replace("<", "＜").replace(">", "＞"), value)


def _agaram_tools(tools: list[dict] | None) -> tuple[list[dict], set[str]]:
    unwrapped = []
    names = set()
    for item in tools or []:
        if not isinstance(item, dict) or item.get("type") != "function" or not isinstance(item.get("function"), dict):
            raise ModelError("Agaram supports only declared function tools")
        function = item["function"]
        name = function.get("name")
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", name) or name in names:
            raise ModelError("Invalid or duplicate declared function name")
        names.add(name)
        unwrapped.append(function)
    return unwrapped, names


def _agaram_prompt(messages: list[dict], tools: list[dict] | None) -> tuple[str, set[str]]:
    """Render Agaram's published ChatML template with unwrapped function schemas."""
    schemas, names = _agaram_tools(tools)
    pieces = []
    if schemas:
        pieces.append("<|im_start|>system\nTools:\n" + _agaram_escape(json.dumps(schemas, ensure_ascii=False)) + "<|im_end|>\n")
    for message in messages:
        role = message.get("role")
        if role not in ("system", "user", "assistant", "tool"):
            raise ModelError("Unexpected conversation role for local Agaram model")
        content = message.get("content") or ""
        if not isinstance(content, str):
            raise ModelError("Agaram supports text messages only")
        body = _agaram_escape(content)
        if role == "tool":
            body = "<tool_response>\n" + body + "\n</tool_response>"
        elif message.get("tool_calls"):
            if role != "assistant":
                raise ModelError("Only assistant messages can contain function calls")
            for call in message["tool_calls"]:
                try:
                    function = call["function"]
                    args = function["arguments"]
                    if isinstance(args, str):
                        args = json.loads(args)
                    name = function["name"]
                except (KeyError, TypeError, ValueError) as exc:
                    raise ModelError("Cannot replay invalid function call") from exc
                if name not in names or not isinstance(args, dict):
                    raise ModelError("Cannot replay undeclared or malformed function call")
                native = _agaram_escape(json.dumps({"name": name, "arguments": args}, ensure_ascii=False))
                body += ("\n" if body else "") + "<tool_call>\n" + native + "\n</tool_call>"
        pieces.append(f"<|im_start|>{role}\n{body}<|im_end|>\n")
    pieces.append("<|im_start|>assistant\n")
    return "".join(pieces), names


def _strict_json_object(value: str):
    def unique_fields(pairs):
        obj = {}
        for key, field in pairs:
            if key in obj:
                raise ValueError("Duplicate JSON field")
            obj[key] = field
        return obj

    def invalid_constant(name):
        raise ValueError("Non-finite JSON number")

    return json.loads(value, object_pairs_hook=unique_fields, parse_constant=invalid_constant)


def _agaram_message(response: dict, names: set[str]) -> dict:
    """Parse one complete native Agaram call; never execute it or accept mixed text."""
    content = response.get("content")
    if not isinstance(content, str):
        raise ModelError("Agaram returned invalid text")
    text = content.strip()
    # llama.cpp may strip special tags from native completion output.
    tagged = re.fullmatch(r"<tool_call>\s*([\s\S]*?)\s*</tool_call>", text, flags=re.IGNORECASE)
    if tagged or text.startswith(("{", "[")):
        body = tagged.group(1) if tagged else text
        try:
            parsed = _strict_json_object(body)
        except (ValueError, TypeError) as exc:
            raise ModelError("Agaram returned malformed tool JSON") from exc
        if not isinstance(parsed, dict) or set(parsed) != {"name", "arguments"}:
            raise ModelError("Agaram returned unexpected structured output")
        name, args = parsed["name"], parsed["arguments"]
        if not isinstance(name, str) or name not in names or not isinstance(args, dict) or len(body) > 16000:
            raise ModelError("Agaram returned an undeclared or invalid function call")
        return _assistant_message({"role": "assistant", "content": "", "tool_calls": [
            {"type": "function", "function": {"name": name, "arguments": args}},
        ]})
    if _AGARAM_RESERVED.search(text):
        raise ModelError("Agaram returned incomplete or unexpected control markup")
    return _assistant_message({"role": "assistant", "content": text})


def _ollama_messages(messages: list[dict]) -> list[dict]:
    """Convert OpenAI tool history to Ollama's native /api/chat shape."""
    copied = []
    tool_names: dict[str, str] = {}
    for message in messages:
        item = copy.deepcopy(message)
        if item.get("role") == "assistant" and item.get("tool_calls"):
            calls = []
            for call in item["tool_calls"]:
                fn = call["function"]
                arguments = fn.get("arguments", {})
                try:
                    if isinstance(arguments, str):
                        arguments = json.loads(arguments)
                except ValueError as exc:
                    raise ModelError("Cannot replay malformed function arguments") from exc
                if not isinstance(arguments, dict):
                    raise ModelError("Function arguments must form an object")
                tool_names[call["id"]] = fn["name"]
                calls.append({"function": {"name": fn["name"], "arguments": arguments}})
            item["tool_calls"] = calls
        if item.get("role") == "tool":
            call_id = item.pop("tool_call_id", None)
            item["tool_name"] = tool_names.get(call_id) or item.pop("name", None) or item.get("tool_name")
            if not item["tool_name"]:
                raise ModelError("Tool response has no matching function name")
        copied.append(item)
    return copied


class Models:
    """Persistent, lazily loaded ASR/TTS + a local HTTP LLM client."""

    def __init__(self):
        base = Path(os.getenv("MODEL_DIR", str(ROOT / "models"))).expanduser()
        self.asr_dir = Path(os.getenv("ASR_MODEL_PATH", str(base / "whisper-base"))).expanduser()
        self.tamil_asr_dir = Path(os.getenv("ASR_TAMIL_MODEL_PATH", str(base / "indicconformer-ta"))).expanduser()
        self.tamil_engine = os.getenv("ASR_TAMIL_ENGINE", "indicconformer")
        if self.tamil_engine not in {"indicconformer","whisper"}:
            raise ModelError("ASR_TAMIL_ENGINE must be indicconformer or whisper")
        self._tamil_asr = None
        self.tts_dir = Path(os.getenv("TTS_MODEL_PATH", str(base / "mithi-v1-edge"))).expanduser()
        self.threads = _int_env("CPU_THREADS", min(4, os.cpu_count() or 1), 1, 64)
        self.max_seconds = _int_env("ASR_MAX_SECONDS", 60, 1, 120)
        self.max_text = _int_env("TTS_MAX_CHARS", 800, 1, 4000)
        self.provider = os.getenv("LLM_PROVIDER", "llama.cpp").lower().strip()
        if self.provider not in ("llama.cpp", "ollama"):
            raise ModelError("LLM_PROVIDER must be llama.cpp or ollama")
        default_port = 8081 if self.provider == "llama.cpp" else 11434
        self.llm_url = _loopback_url(os.getenv("LLM_BASE_URL", f"http://127.0.0.1:{default_port}"))
        self.model = os.getenv("LLM_MODEL", "agaram-local").strip()
        if not self.model or (self.provider == "ollama" and self.model.lower().endswith(("cloud", "cloud:latest"))):
            raise ModelError("Select an installed local model; cloud model names are not allowed")
        self.llm_timeout = _int_env("LLM_TIMEOUT", 90, 1, 600)
        self.max_tokens = _int_env("LLM_MAX_TOKENS", 160, 16, 1024)
        try:
            self.temperature = float(os.getenv("LLM_TEMPERATURE", "0" if "agaram" in self.model.lower() else "0.4"))
        except ValueError as exc:
            raise ModelError("LLM_TEMPERATURE must be a number") from exc
        if not 0 <= self.temperature <= 2:
            raise ModelError("LLM_TEMPERATURE must be between 0 and 2")
        self.voice = os.getenv("TTS_VOICE", "charvi")
        self._asr = None
        self._tts = None
        self._asr_lock = threading.Lock()
        self._tts_lock = threading.Lock()
        self._llm_lock = threading.Lock()
        self._opener = build_opener(ProxyHandler({}), _NoRedirect())

    def _json_http(self, endpoint: str, payload: dict | None = None, *, timeout: int | None = None) -> dict:
        data = None if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
        request = Request(
            self.llm_url + endpoint, data=data,
            headers={"Accept": "application/json", "Content-Type": "application/json"},
            method="GET" if data is None else "POST",
        )
        try:
            with self._opener.open(request, timeout=timeout or self.llm_timeout) as response:
                raw = response.read(2_000_001)
                if len(raw) > 2_000_000:
                    raise ModelError("Local model response exceeds 2 MB")
        except HTTPError as exc:
            raise ModelError(f"Local model server returned HTTP {exc.code}; check model name and server logs") from exc
        except (URLError, OSError, TimeoutError) as exc:
            raise ModelError("Local model server is unreachable or timed out; see docs/models.md") from exc
        try:
            value = json.loads(raw)
        except (UnicodeError, ValueError) as exc:
            raise ModelError("Local model server returned invalid JSON") from exc
        if not isinstance(value, dict):
            raise ModelError("Local model server returned an unexpected response")
        return value

    def _whisper_status(self) -> dict:
        missing = _missing(self.asr_dir, ASR_FILES)
        dep = all(_module_present(name) for name in ("faster_whisper", "numpy", "soxr"))
        return {"ready": not missing and dep, "loaded": self._asr is not None,
                "engine": "faster-whisper/base (CPU int8)",
                "detail": "Missing model files; run setup" if missing else
                "Install requirements-models.txt" if not dep else "Configured"}

    def _tamil_asr_status(self) -> dict:
        if self.tamil_engine=="whisper": return self._whisper_status()
        missing=_missing(self.tamil_asr_dir,("model.int8.onnx","tokens.txt"))
        dep=all(_module_present(name) for name in ("sherpa_onnx","numpy","soxr"))
        return {"ready":not missing and dep,"loaded":self._tamil_asr is not None,"engine":"IndicConformer Tamil (CPU int8 ONNX)","detail":"Missing Tamil model files; run setup_models.py tamil-asr" if missing else "Install requirements-models.txt" if not dep else "Configured"}

    def _asr_status(self) -> dict:
        ta=self._tamil_asr_status()
        en=self._whisper_status()
        return {"ready":ta["ready"] and en["ready"],"tamil":ta,"english_auto":en,"detail":"Tamil and English/auto configured" if ta["ready"] and en["ready"] else "One or both ASR models unavailable"}

    def _tts_status(self) -> dict:
        missing = _missing(self.tts_dir, TTS_FILES)
        deps = ("torch", "transformers", "safetensors", "sentencepiece", "numpy", "soundfile",
                "misaki", "espeakng_loader", "phonemizer", "spacy", "en_core_web_sm")
        installed = all(_module_present(dep) for dep in deps)
        # Pinned audited executable code only; no arbitrary executable model repository.
        try:
            verified = not missing and hashlib.sha256((self.tts_dir / "run.py").read_bytes()).hexdigest() == MITHI_CODE_SHA256
        except OSError:
            verified = False
        detail = ("Missing model files; run setup" if missing else
                  "Mithi run.py does not match the inspected pinned version" if not verified else
                  "Install requirements-models.txt" if not installed else "Configured")
        return {"ready": bool(verified and installed), "loaded": self._tts is not None,
                "engine": "Mithi v1 Edge (CPU)", "detail": detail}

    def _llm_status(self) -> dict:
        endpoint = "/v1/models" if self.provider == "llama.cpp" else "/api/tags"
        try:
            info = self._json_http(endpoint, timeout=2)
            if self.provider == "llama.cpp":
                names = [item.get("id") for item in info.get("data", []) if isinstance(item, dict)]
            else:
                names = [item.get("name") or item.get("model") for item in info.get("models", [])
                         if isinstance(item, dict) and not (item.get("remote_model") or item.get("remote_host"))]
            ready = self.model in names or (self.provider == "ollama" and self.model + ":latest" in names)
            detail = "Local model available" if ready else "Configured model is not listed; check LLM_MODEL"
        except (ModelError, TypeError):
            ready, detail = False, "Local model server not ready; see docs/models.md"
        return {"ready": ready, "engine": self.provider, "model": self.model, "detail": detail}

    def health(self) -> dict:
        """Configuration/connection probe, not an inference or quality test."""
        asr, tts, llm = self._asr_status(), self._tts_status(), self._llm_status()
        return {"ready": all(part["ready"] for part in (asr, tts, llm)), "asr": asr, "tts": tts, "llm": llm}

    def transcribe(self, wav: bytes, language: str) -> str:
        lang = _language(language, True)
        _check_wav(wav, self.max_seconds)
        with self._asr_lock:
            if lang=="ta" and self.tamil_engine=="indicconformer":
                status=self._tamil_asr_status()
                if not status["ready"]: raise ModelError(status["detail"])
                try:
                    import numpy as np
                    samples=_wav_samples(wav)
                    if not samples.size or np.sqrt(np.mean(samples*samples))<0.001:
                        return ""
                    if self._tamil_asr is None:
                        import sherpa_onnx
                        self._tamil_asr=sherpa_onnx.OfflineRecognizer.from_nemo_ctc(
                            model=str(self.tamil_asr_dir/"model.int8.onnx"),tokens=str(self.tamil_asr_dir/"tokens.txt"),
                            num_threads=self.threads,provider="cpu")
                    stream=self._tamil_asr.create_stream()
                    stream.accept_waveform(16000,samples)
                    self._tamil_asr.decode_stream(stream)
                    return stream.result.text.strip()
                except Exception as exc:
                    raise ModelError("Local Tamil ASR could not decode this audio") from exc
            if self._asr is None:
                status = self._whisper_status()
                if not status["ready"]:
                    raise ModelError(status["detail"])
                try:
                    from faster_whisper import WhisperModel
                    self._asr = WhisperModel(str(self.asr_dir.resolve()), device="cpu", compute_type="int8",
                                             cpu_threads=self.threads, num_workers=1, local_files_only=True)
                except Exception as exc:
                    raise ModelError("Failed to load local ASR files or CPU runtime") from exc
            try:
                segments, _ = self._asr.transcribe(_wav_samples(wav), language=None if lang == "auto" else lang,
                                                    beam_size=1, task="transcribe", vad_filter=True,
                                                    condition_on_previous_text=False, temperature=0.0)
                transcript=" ".join(segment.text.strip() for segment in segments if segment.text.strip()).strip()
                if len(transcript)>1000:
                    raise ModelError("Transcription exceeded the safe turn limit; repeat a shorter utterance")
                return transcript
            except Exception as exc:
                raise ModelError("Local ASR could not transcribe the supplied audio") from exc

    def speak(self, text: str, language: str) -> bytes:
        lang = _language(language, False)
        if not isinstance(text, str) or not text.strip() or len(text) > self.max_text:
            raise ModelError(f"Text must be 1–{self.max_text} characters")
        with self._tts_lock:
            if self._tts is None:
                status = self._tts_status()
                if not status["ready"]:
                    raise ModelError(status["detail"])
                try:
                    import torch
                    torch.set_num_threads(self.threads)
                    # Force offline loading of Transformer resources. Setup explicitly supplies files.
                    os.environ["HF_HUB_OFFLINE"] = "1"
                    os.environ["TRANSFORMERS_OFFLINE"] = "1"
                    spec = importlib.util.spec_from_file_location("_local_mithi_v1", self.tts_dir.resolve() / "run.py")
                    if spec is None or spec.loader is None:
                        raise ModelError("Mithi runtime could not be loaded")
                    module = importlib.util.module_from_spec(spec)
                    spec.loader.exec_module(module)
                    self._tts = module.Mithi(model_dir=str(self.tts_dir.resolve()), device="cpu")
                except Exception as exc:
                    raise ModelError("Failed to load local Tamil TTS; check model files and dependencies") from exc
            if self.voice not in self._tts.voices:
                raise ModelError("TTS_VOICE is not present in the installed Mithi model")
            try:
                import numpy as np
                samples = np.asarray(self._tts.synthesize(text.strip(), lang=lang, voice=self.voice), dtype=np.float32)
                if samples.ndim != 1 or not samples.size or not np.isfinite(samples).all():
                    raise ModelError("TTS returned invalid audio")
                if samples.size > 24000 * 180:
                    raise ModelError("Synthesized audio exceeds 180 seconds")
                pcm = np.rint(np.clip(samples, -1.0, 1.0) * 32767).astype("<i2")
                buf = io.BytesIO()
                with wave.open(buf, "wb") as f:
                    f.setnchannels(1)
                    f.setsampwidth(2)
                    f.setframerate(24000)
                    f.writeframes(pcm.tobytes())
                return buf.getvalue()
            except ModelError:
                raise
            except Exception as exc:
                raise ModelError("Local Tamil TTS synthesis failed") from exc

    def chat(self, messages: list[dict], tools: list[dict] | None = None) -> dict:
        if not isinstance(messages, list) or not messages:
            raise ModelError("Chat requires at least one message")
        # The caller owns authorization and validation before executing tool calls.
        with self._llm_lock:
            if self.provider == "ollama":
                # A local Ollama instance can proxy remote models. Fail closed on missing/remote models.
                if not self._llm_status()["ready"]:
                    raise ModelError("The configured local Ollama model is not available")
                payload = {"model": self.model, "messages": _ollama_messages(messages), "stream": False,
                           "think": False, "options": {"temperature": self.temperature, "num_ctx": 2048, "num_predict": self.max_tokens, "num_gpu": 0, "num_thread": self.threads}}
                if tools:
                    payload["tools"] = tools
                result = self._json_http("/api/chat", payload)
                return _assistant_message(result.get("message", {}))
            if "agaram" in self.model.lower():
                prompt, names = _agaram_prompt(messages, tools)
                result = self._json_http(
                    "/completion", {"prompt": prompt, "n_predict": self.max_tokens,
                                    "temperature": self.temperature, "stop": ["<|im_end|>"],
                                    "cache_prompt": True, "stream": False},
                )
                return _agaram_message(result, names)
            payload = {"model": self.model, "messages": messages, "stream": False,
                       "temperature": self.temperature, "max_tokens": self.max_tokens,
                       "chat_template_kwargs": {"enable_thinking": False}}
            if tools:
                payload["tools"] = tools
                payload["tool_choice"] = "auto"
                payload["parallel_tool_calls"] = False
            result = self._json_http("/v1/chat/completions", payload)
            try:
                return _assistant_message(result["choices"][0]["message"])
            except (KeyError, TypeError, IndexError) as exc:
                raise ModelError("Local llama.cpp server did not return a chat message") from exc
