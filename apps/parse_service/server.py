"""Launch the pinned local vLLM server without adding another HTTP API."""

from __future__ import annotations

import argparse
import math
import os
from pathlib import Path

LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}


def build_vllm_command(
    *,
    vllm_path: Path,
    model_repo: Path,
    host: str,
    port: int,
    gpu_memory_utilization: str,
) -> list[str]:
    if host not in LOOPBACK_HOSTS:
        raise ValueError("Parse service must bind a loopback host")
    if not 1 <= port <= 65535:
        raise ValueError("Parse service port must be between 1 and 65535")
    utilization = float(gpu_memory_utilization)
    if not math.isfinite(utilization) or not 0 < utilization <= 1:
        raise ValueError("GPU memory utilization must be in (0, 1]")
    return [
        str(vllm_path),
        "serve",
        str(model_repo),
        "--served-model-name",
        "nemotron-parse",
        "--trust-remote-code",
        "--dtype",
        "bfloat16",
        "--distributed-executor-backend",
        "uni",
        "--tensor-parallel-size",
        "1",
        "--data-parallel-size",
        "1",
        "--max-model-len",
        "16384",
        "--max-num-seqs",
        "4",
        "--max-num-batched-tokens",
        "16384",
        "--gpu-memory-utilization",
        str(gpu_memory_utilization),
        "--no-enable-prefix-caching",
        "--limit-mm-per-prompt",
        '{"image":1}',
        "--attention-config",
        '{"flash_attn_version":3}',
        "--chat-template",
        str(model_repo / "chat_template.jinja"),
        "--host",
        host,
        "--port",
        str(port),
    ]


def serve(
    *,
    vllm_path: Path,
    model_repo: Path,
    host: str,
    port: int,
    gpu_memory_utilization: str,
) -> None:
    if not vllm_path.is_file():
        raise FileNotFoundError(f"vLLM executable not found: {vllm_path}")
    if not (model_repo / "config.json").is_file():
        raise FileNotFoundError(f"Local model config not found: {model_repo / 'config.json'}")
    if not (model_repo / "chat_template.jinja").is_file():
        raise FileNotFoundError(f"Local chat template not found: {model_repo / 'chat_template.jinja'}")
    command = build_vllm_command(
        vllm_path=vllm_path,
        model_repo=model_repo,
        host=host,
        port=port,
        gpu_memory_utilization=gpu_memory_utilization,
    )
    os.execv(command[0], command)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--vllm", dest="vllm_path", type=Path, required=True)
    parser.add_argument("--model-repo", type=Path, required=True)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--gpu-memory-utilization", default="0.85")
    return parser.parse_args()


def main() -> None:
    serve(**vars(parse_args()))


if __name__ == "__main__":
    main()
