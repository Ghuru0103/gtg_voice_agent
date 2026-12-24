#!/usr/bin/env python3
"""Explicitly fetch pinned local voice model assets. Never execute downloaded code."""
from __future__ import annotations

import argparse
import hashlib
import os
import tempfile
from pathlib import Path
from urllib.parse import quote
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parent.parent
# (relative path, expected byte count, SHA-256 of LFS/explicit file or Git blob SHA-1 of small files).
ASSETS = {
    "asr": (
        "Systran/faster-whisper-base", "ebe41f70d5b6dfa9166e2c581c45c9c0cfc57b66", "whisper-base",
        (
            ("README.md", 1991, "git:cddfec65ffb3e3df45d2234f09f3d261bf9a9c0a"),
            ("config.json", 2309, "git:867cf1a0fece1394e01d55e287ba2f09a577c046"),
            ("model.bin", 145217532, "sha256:d01c3014881c9c6f3133c182f3d2887eb6ca1c789a7538c5c007196857a0a6a9"),
            ("tokenizer.json", 2203239, "git:7818adb6de9fa3064d3ff81226fdd675be1f6344"),
            ("vocabulary.txt", 459861, "git:c9074644d9d1205686f16d411564729461324b75"),
        ),
    ),
    "tamil-asr": (
        "csndhanasekar/sherpa-onnx-indicconformer-ta-int8", "a41ba03ed8e489eda5e108cb49099b7c9cf83e8b", "indicconformer-ta",
        (
            ("LICENSE",207,"git:e9a8ed4223d7513eab502b414e6e4032dcc9688d"),
            ("README.md",1650,"git:c5ccd3a00a377e04e0f769a3e35fd858d7cafc6e"),
            ("model.int8.onnx",137563718,"sha256:dfedd42ca1a143fa0f08808b6b5d8f03d1a86e904d68375b335e39417128c0de"),
            ("tokens.txt",3299,"git:cff8db72c6d6f388c54eef3809b3fd365ce5f55a"),
        ),
    ),
    "tts": (
        "Oomni/mithi-v1-edge", "7daa03162a35644293950c8db367d9690e9552ee", "mithi-v1-edge",
        (
            ("LICENSE", 11357, "git:261eeb9e9f8b2b4b0d119366dda99c6fd7d35c64"),
            ("README.md", 5946, "git:9d8e1591e50a446a9d44b746af6b6b0ce80e3cbc"),
            ("config.json", 3787, "git:beb10cd00544bb9aa4ebee41a6c4bf91b2541c97"),
            ("decoder.safetensors", 19736732, "sha256:69b5f20939c3f55b1f239ca029bcd5c316befbf4b60b7b4bf6d1c1b0992f2470"),
            ("indic_encoder/config.json", 763, "git:0fe8fea31dd37b575dc1d86ce697ea37ee4da449"),
            ("indic_encoder/model.safetensors", 12011104, "sha256:19665613cdaeac7611eb391b56f8183c3737ad640dbb477f08d396cc5b05e96d"),
            ("indic_encoder/old2new.npy", 1600128, "sha256:5aafbba764e27ff63fad04dbb5a297cc00fb01cb63b29a0efcd4a532a8d3aa54"),
            ("indic_encoder/spiece.model", 5646064, "sha256:3a1173c2b6e144a02c001e289a05b5dbefddf247c50d4dcf42633158b2968fcb"),
            ("run.py", 358174, "sha256:5147c3e72e0340c65dff0e148a8019c21dc4b94c5dd475ea42b4518534ed606d"),
            ("voices.safetensors", 5840, "sha256:f4412a2acff7e3791369220d1914f084647e44f2e56b6b5fe9682ee75d8311cb"),
            ("writer.safetensors", 7020676, "sha256:5e477026bb35bca514d6f977eb6fc5c2f8b0561537d77d25f37dbcebfaa6755f"),
        ),
    ),
    "agaram": (
        "dsashwin/agaram-2.5b-instruct-v2-gguf", "01417cf32b3de9d175fe694647b8db1dd47df790", "agaram",
        (
            ("LICENSE", 11362, "git:b6db84186926f4d73151ee0a9af806d2d9aeddf5"),
            ("NOTICE", 1446, "git:ddb379b9e7fced472e8f001c5a1d1d19f65e1bbb"),
            ("README.md", 5682, "git:834a9307b7c892c525d9f199e3a88b9d65bd77a5"),
            ("agaram-2.5b-instruct-v2-Q4_K_M.gguf", 1559725920, "sha256:f3e61e6b52a03d8bd503028f56016ce7e8a60e1ec82df2cb2cb91a09495e8831"),
        ),
    ),
    "llm": (
        "ggml-org/Qwen3-1.7B-GGUF", "daeb8e2d528a760970442092f6bf1e55c3b659eb", "qwen3",
        (
            ("README.md", 127, "git:a54b50d8708aca5916adc6081bd665fb4da12cc9"),
            ("Qwen3-1.7B-Q4_K_M.gguf", 1282439264, "sha256:d2387ca2dbfee2ffabce7120d3770dadca0b293052bc2f0e138fdc940d9bc7b5"),
        ),
    ),
}


def digest(path: Path, size: int, method: str) -> str:
    if method == "git":
        h = hashlib.sha1()
        h.update(f"blob {size}\0".encode())
    else:
        h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def matches(path: Path, size: int, checksum: str) -> bool:
    method, wanted = checksum.split(":", 1)
    return path.is_file() and path.stat().st_size == size and digest(path, size, method) == wanted


def fetch(repo: str, commit: str, target: Path, filename: str, size: int, checksum: str):
    path = target / filename
    if matches(path, size, checksum):
        print(f"Verified existing {path.name}", flush=True)
        return
    if path.exists():
        raise RuntimeError(f"{path} exists but does not match pinned hash; move it aside and retry")
    path.parent.mkdir(parents=True, exist_ok=True)
    url = f"https://huggingface.co/{repo}/resolve/{commit}/{quote(filename, safe='/')}"
    temp = None
    try:
        with tempfile.NamedTemporaryFile(prefix=".download-", dir=path.parent, delete=False) as f:
            temp = Path(f.name)
            total = 0
            # Use a public URL only and no authentication tokens.
            with urlopen(Request(url, headers={"User-Agent": "tamil-voice-agent-model-setup/1.0"}), timeout=90) as response:
                if response.status != 200 or not response.geturl().startswith("https://"):
                    raise RuntimeError("Expected an HTTPS model asset response")
                while True:
                    chunk = response.read(1024 * 1024)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > size:
                        raise RuntimeError("Received more data than pinned file size")
                    f.write(chunk)
        if not matches(temp, size, checksum):
            raise RuntimeError("Hash or size mismatch; downloaded file rejected")
        temp.replace(path)
        temp = None
        print(f"Verified download {path.name} ({size / 1_000_000:.1f} MB)", flush=True)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("components", metavar="COMPONENT", nargs="*", default=None,
                        help="asr, tamil-asr, tts, llm, agaram (default asr tamil-asr tts agaram)")
    parser.add_argument("--model-dir", type=Path,
                        default=Path(os.getenv("MODEL_DIR", str(ROOT / "models"))).expanduser())
    parser.add_argument("--list", action="store_true", help="Show planned downloads without network or filesystem changes")
    args = parser.parse_args()
    components = list(dict.fromkeys(args.components or ("asr", "tamil-asr", "tts", "agaram")))
    if any(name not in ASSETS for name in components):
        parser.error("COMPONENT must be asr, tamil-asr, tts, llm or agaram")
    total = sum(asset[1] for name in components for asset in ASSETS[name][3])
    print(f"Selected model assets: {total / 1_000_000:.1f} MB (minus verified cached files)")
    for name in components:
        repo, revision, folder, assets = ASSETS[name]
        print(f"{name.upper()}: {repo} @ {revision}")
        if args.list:
            continue
        for filename, size, checksum in assets:
            try:
                fetch(repo, revision, args.model_dir / folder, filename, size, checksum)
            except (OSError, RuntimeError) as exc:
                parser.exit(1, f"Setup stopped: {filename}: {exc}\nRun again to resume verified files.\n")
    if not args.list:
        print("Selected model assets verified. See docs/models.md for CPU runtime installation and server launch.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
