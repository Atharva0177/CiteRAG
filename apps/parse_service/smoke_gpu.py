"""Run explicit local GPU smokes; routine pytest never invokes these paths."""

from __future__ import annotations

import argparse
import base64
import json
import platform
import time
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

TASK_PROMPT = "</s><s><predict_bbox><predict_classes><output_markdown><predict_text_in_pic>"
DEFAULT_MODEL_REPO = Path("storage/models/Nemotron-3.5-Parse")


def validate_loopback_url(url: str) -> str:
    parsed = urlparse(url)
    if parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "localhost", "::1"}:
        raise ValueError("Parse smoke endpoint must use HTTP on a loopback host")
    return url.rstrip("/")


def build_chat_payload(image: bytes, *, model: str, max_tokens: int) -> dict:
    encoded = base64.b64encode(image).decode("ascii")
    return {
        "model": model,
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": TASK_PROMPT},
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:image/png;base64,{encoded}"},
                    },
                ],
            }
        ],
        "temperature": 0,
        "max_tokens": max_tokens,
        "top_k": 1,
        "repetition_penalty": 1.1,
        "skip_special_tokens": False,
    }


def cuda_details(torch) -> dict:
    if not torch.cuda.is_available():
        raise RuntimeError("CUDA is unavailable in the selected parse environment")
    properties = torch.cuda.get_device_properties(0)
    return {
        "python": platform.python_version(),
        "torch": torch.__version__,
        "torch_cuda": torch.version.cuda,
        "device_name": properties.name,
        "compute_capability": list(torch.cuda.get_device_capability(0)),
        "total_memory_bytes": properties.total_memory,
        "total_memory_gib": round(properties.total_memory / 1024**3, 3),
    }


def tensor_smoke() -> dict:
    import torch

    details = cuda_details(torch)
    torch.cuda.reset_peak_memory_stats()
    left = torch.arange(64, device="cuda", dtype=torch.bfloat16).reshape(8, 8)
    right = torch.eye(8, device="cuda", dtype=torch.bfloat16)
    result = left @ right
    torch.cuda.synchronize()
    if not torch.equal(result, left) or not torch.isfinite(result.float()).all():
        raise RuntimeError("GPU BF16 matrix multiplication produced an invalid result")
    details.update(
        {
            "tensor_operation": "bf16_matmul_identity",
            "tensor_result_correct": True,
            "allocated_memory_bytes": torch.cuda.memory_allocated(),
            "peak_memory_bytes": torch.cuda.max_memory_allocated(),
        }
    )
    return details


def model_load_smoke(model_repo: Path) -> dict:
    import torch
    from transformers import AutoModel, AutoProcessor

    details = cuda_details(torch)
    torch.cuda.reset_peak_memory_stats()
    model = AutoModel.from_pretrained(
        model_repo,
        trust_remote_code=True,
        dtype=torch.bfloat16,
        local_files_only=True,
    ).to("cuda")
    model.eval()
    processor = AutoProcessor.from_pretrained(
        model_repo,
        trust_remote_code=True,
        local_files_only=True,
    )
    torch.cuda.synchronize()
    parameter_count = sum(parameter.numel() for parameter in model.parameters())
    details.update(
        {
            "model_repo": str(model_repo),
            "transformers_model_class": type(model).__name__,
            "processor_class": type(processor).__name__,
            "parameter_count_with_shared_weights": parameter_count,
            "model_loaded_on": str(next(model.parameters()).device),
            "model_dtype": str(next(model.parameters()).dtype),
            "allocated_memory_bytes": torch.cuda.memory_allocated(),
            "peak_memory_bytes": torch.cuda.max_memory_allocated(),
        }
    )
    return details


def wait_for_server(base_url: str, timeout: float) -> dict:
    base_url = validate_loopback_url(base_url)
    deadline = time.monotonic() + timeout
    last_error = "not attempted"
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(f"{base_url}/models", timeout=5) as response:
                if response.status == 200:
                    return json.load(response)
        except (OSError, ValueError) as exc:
            last_error = f"{type(exc).__name__}: {exc}"
            time.sleep(2)
    raise TimeoutError(f"vLLM did not become ready within {timeout:.0f}s; last error: {last_error}")


def request_smoke(base_url: str, image_path: Path, max_tokens: int) -> dict:
    base_url = validate_loopback_url(base_url)
    payload = build_chat_payload(image_path.read_bytes(), model="nemotron-parse", max_tokens=max_tokens)
    request = urllib.request.Request(
        f"{base_url}/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": "Bearer EMPTY"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=1800) as response:
        body = json.load(response)
    return {
        "image": str(image_path),
        "model": body.get("model"),
        "finish_reason": body["choices"][0].get("finish_reason"),
        "usage": body.get("usage"),
        "raw_output": body["choices"][0]["message"]["content"],
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("tensor")
    model = subparsers.add_parser("model-load")
    model.add_argument("--model-repo", type=Path, default=DEFAULT_MODEL_REPO)
    wait = subparsers.add_parser("wait")
    wait.add_argument("--base-url", default="http://127.0.0.1:8000/v1")
    wait.add_argument("--timeout", type=float, default=900)
    request = subparsers.add_parser("request")
    request.add_argument("image", type=Path)
    request.add_argument("--base-url", default="http://127.0.0.1:8000/v1")
    request.add_argument("--max-tokens", type=int, default=8744)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    if args.command == "tensor":
        result = tensor_smoke()
    elif args.command == "model-load":
        result = model_load_smoke(args.model_repo)
    elif args.command == "wait":
        result = wait_for_server(args.base_url, args.timeout)
    else:
        result = request_smoke(args.base_url, args.image, args.max_tokens)
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
