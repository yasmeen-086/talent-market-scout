"""Start a local instruction model on a Linux app host without external API keys."""

import atexit
import hashlib
import platform
import subprocess
import tarfile
import tempfile
from pathlib import Path
from time import monotonic, sleep

import httpx
from langchain_openai import ChatOpenAI

VERSION = "b8038"
RUNTIME_URL = ("https://github.com/yasmeen-086/talent-market-scout/releases/download/"
               "cloud-runtime-v1/llama-server-linux-x64.tar.gz")
RUNTIME_HASH = "6358cd8d3f562563be2a3f83c43db02560e8d1df296cd72b8c731aef540d2e44"
MODEL_URL = ("https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF/resolve/main/"
             "qwen2.5-0.5b-instruct-q4_k_m.gguf")
MODEL_HASH = "74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db"
MODEL_NAME = "qwen2.5-0.5b-instruct"
SERVER = "http://127.0.0.1:8097"


def verify_asset(target: Path, expected_hash: str) -> bool:
    if not target.is_file():
        return False
    with target.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest() == expected_hash


def download(url: str, target: Path, expected_hash: str) -> None:
    if verify_asset(target, expected_hash):
        return
    temporary = target.with_suffix(".download")
    try:
        with httpx.stream("GET", url, follow_redirects=True, timeout=60) as response:
            response.raise_for_status()
            with temporary.open("wb") as output:
                for block in response.iter_bytes(1024 * 1024):
                    output.write(block)
        if not verify_asset(temporary, expected_hash):
            raise RuntimeError("The hosted model download failed its checksum.")
        temporary.replace(target)
    except (httpx.HTTPError, OSError) as exc:
        raise RuntimeError("The hosted model download did not complete. Please try again.") from exc
    finally:
        temporary.unlink(missing_ok=True)


def start_model() -> ChatOpenAI:
    if platform.system() != "Linux" or platform.machine() != "x86_64":
        raise RuntimeError("The hosted entry point requires Linux x86-64. Run app.py locally.")

    root = Path(tempfile.gettempdir()) / f"talent-scout-{VERSION}"
    root.mkdir(mode=0o700, exist_ok=True)
    archive = root / "llama-server.tar.gz"
    download(RUNTIME_URL, archive, RUNTIME_HASH)
    model_path = root / "qwen.gguf"
    download(MODEL_URL, model_path, MODEL_HASH)
    runtime = root / "llama"
    binary = next(runtime.rglob("llama-server"), None) if runtime.exists() else None
    if binary is None:
        # The archive is hash-pinned and extracted with Python's data filter.
        runtime.mkdir(exist_ok=True)
        with tarfile.open(archive) as package:
            package.extractall(runtime, filter="data")
        binary = next(runtime.rglob("llama-server"), None)
    if binary is None:
        raise RuntimeError("The hosted model runtime could not be unpacked.")
    command = [
        str(binary), "--model", str(model_path), "--jinja", "--host", "127.0.0.1",
        "--port", "8097", "--ctx-size", "12288", "--parallel", "3",
        "--threads", "2", "--batch-size", "128", "--n-gpu-layers", "0", "--alias", MODEL_NAME,
    ]
    try:
        with (root / "model.log").open("wb") as log:
            process = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT)
    except OSError as exc:
        raise RuntimeError("The hosted model runtime could not execute on this server.") from exc
    atexit.register(process.terminate)
    end = monotonic() + 45
    while monotonic() < end and process.poll() is None:
        try:
            if httpx.get(f"{SERVER}/health", timeout=2).is_success:
                return ChatOpenAI(
                    base_url=f"{SERVER}/v1", model=MODEL_NAME, api_key="local", temperature=0,
                    timeout=10, max_retries=0, max_tokens=430,
                )
        except httpx.HTTPError:
            pass
        sleep(1)
    if process.poll() is None:
        process.terminate()
    raise RuntimeError("The hosted model could not start. Please try again.")
