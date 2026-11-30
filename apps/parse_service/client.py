"""Run the explicit P0 three-page parser smoke; pytest never invokes the live path."""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import subprocess
import urllib.request
from copy import deepcopy
from datetime import UTC, datetime
from importlib.metadata import PackageNotFoundError, version
from io import BytesIO
from pathlib import Path
from typing import Any

from apps.parse_service.render import (
    RenderedPage,
    add_pdf_bboxes,
    draw_overlay,
    render_pdf_page,
)
from apps.parse_service.smoke_gpu import TASK_PROMPT, build_chat_payload, validate_loopback_url

MODEL = "nemotron-parse"
MODEL_REVISION = "ea2e1fe486bea3e7d0d505df9bafa4ad562407a0"
PARSE_SAMPLING = {
    "max_tokens": 8744,
    "temperature": 0,
    "top_k": 1,
    "repetition_penalty": 1.1,
}
REQUIRED_SAMPLE_IDS = {"digital", "scanned", "table"}
DOCLING_NOT_RUN = {
    "activated": False,
    "result": "not_run",
    "reason": "local parser succeeded",
}


def _parser_types():
    from nemotron_parse.inference import DocumentParser, GenerationSettings

    return DocumentParser, GenerationSettings


class LocalVLLMBackend:
    """Adapt the fixed local HTTP contract to NVIDIA's DocumentParser backend API."""

    def __init__(self, base_url: str):
        self.base_url = validate_loopback_url(base_url)

    def __call__(self, image: Any, *, prompt: str, stage: str, settings: Any) -> dict[str, Any]:
        if stage not in {"fullpage", "crop"} or prompt != TASK_PROMPT:
            raise ValueError("P0 double-pass backend accepts only the exact full-page/crop prompt")
        stream = BytesIO()
        image.save(stream, format="PNG")
        payload = build_chat_payload(stream.getvalue(), model=MODEL, max_tokens=settings.max_tokens)
        payload.update(
            {
                "temperature": settings.temperature,
                "top_k": settings.top_k,
                "repetition_penalty": settings.repetition_penalty,
                "top_p": settings.top_p,
                "seed": settings.seed,
            }
        )
        request = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "Authorization": "Bearer EMPTY"},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=1800) as response:
            body = json.load(response)
        choice = body["choices"][0]
        return {
            "raw_out": choice["message"].get("content") or "",
            "finish_reason": choice.get("finish_reason"),
            "usage": body.get("usage", {}),
        }


def build_parser(base_url: str):
    parser_type, settings_type = _parser_types()
    return parser_type(
        backend=LocalVLLMBackend(base_url),
        model=MODEL,
        fullpage=settings_type(**PARSE_SAMPLING),
        crop=settings_type(**PARSE_SAMPLING),
        merge_policy="alternatives",
    )


def validate_document(document: dict[str, Any], *, image_size: tuple[int, int]) -> None:
    inference = document.get("inference", {})
    if inference.get("image_size") != list(image_size):
        raise ValueError("Postprocessing did not use the actual render size")
    stages = document.get("stages", {})
    fullpage = stages.get("fullpage", {})
    responses = [("fullpage", fullpage), *(("crop", crop) for crop in stages.get("crops", []))]
    for stage, response in responses:
        raw = response.get("raw_out")
        if response.get("finish_reason") not in {"stop", "eos"}:
            raise ValueError(f"{stage} generation was truncated or incomplete")
        if not isinstance(raw, str) or not raw.strip():
            raise ValueError(f"{stage} generation returned empty raw output")
    raw = fullpage.get("raw_out", "")
    if not all(token in raw for token in ("<x_", "<y_", "<class_")):
        raise ValueError("Raw full-page output is missing parser control tokens")
    if not isinstance(document.get("markdown"), str) or not document["markdown"].strip():
        raise ValueError("Postprocessed markdown is empty")
    blocks = document.get("blocks")
    if not isinstance(blocks, list) or not blocks:
        raise ValueError("Postprocessed document has no blocks")
    required = {"class", "bbox", "bbox_pixels", "text"}
    for index, block in enumerate(blocks):
        missing = required.difference(block)
        if missing:
            raise ValueError(f"Block {index} missing required fields: {sorted(missing)}")


def _intersection_over_union(left: list[float], right: list[float]) -> float:
    intersection_width = max(0.0, min(left[2], right[2]) - max(left[0], right[0]))
    intersection_height = max(0.0, min(left[3], right[3]) - max(left[1], right[1]))
    intersection = intersection_width * intersection_height
    left_area = max(0.0, left[2] - left[0]) * max(0.0, left[3] - left[1])
    right_area = max(0.0, right[2] - right[0]) * max(0.0, right[3] - right[1])
    union = left_area + right_area - intersection
    return intersection / union if union else 0.0


def overlap_observations(blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    observations = []
    for left_index, left in enumerate(blocks):
        if left.get("class") not in {"Table", "Chart"}:
            continue
        for right_index in range(left_index + 1, len(blocks)):
            right = blocks[right_index]
            if right.get("class") != left.get("class"):
                continue
            overlap = _intersection_over_union(left["bbox_pixels"], right["bbox_pixels"])
            if overlap > 0:
                observations.append(
                    {
                        "block_indices": [left_index, right_index],
                        "class": left["class"],
                        "intersection_over_union": overlap,
                    }
                )
    return observations


def assemble_proof(
    *,
    sample: dict[str, Any],
    source_path: Path,
    rendered: RenderedPage,
    document: dict[str, Any],
    runtime: dict[str, Any],
) -> dict[str, Any]:
    postprocessed = {key: deepcopy(document.get(key)) for key in ("raw_out", "markdown", "blocks", "warnings")}
    postprocessed["coordinate_frame"] = document.get("coordinate_frame")
    postprocessed = add_pdf_bboxes(postprocessed, rendered.metadata)
    stages = deepcopy(document["stages"])
    inference = deepcopy(document["inference"])
    return {
        "schema_version": 1,
        "status": "passed",
        "sample": deepcopy(sample),
        "source": {
            "path": source_path.as_posix(),
            "sha256": sample["sha256"],
            "page_number": sample["page_number"],
        },
        "render": {
            **deepcopy(rendered.metadata),
            "png_sha256": hashlib.sha256(rendered.png_bytes).hexdigest(),
            "pixels_sha256": hashlib.sha256(rendered.image.tobytes()).hexdigest(),
        },
        "parse_contract": {
            "model": MODEL,
            "model_revision": MODEL_REVISION,
            "mode": "double",
            "merge_policy": "alternatives",
            "prompt": TASK_PROMPT,
            "stage_sampling": {
                "fullpage": deepcopy(PARSE_SAMPLING),
                "crop": deepcopy(PARSE_SAMPLING),
            },
            "skip_special_tokens": False,
        },
        "runtime": deepcopy(runtime),
        "raw_output": stages["fullpage"]["raw_out"],
        "raw_stages": stages,
        "postprocessed": postprocessed,
        "inference": inference,
        "double_pass": {
            "request_count": inference.get("requests"),
            "region_count": len(inference.get("regions", [])),
            "crop_count": len(stages.get("crops", [])),
            "overlap_hypotheses": overlap_observations(postprocessed["blocks"]),
        },
        "fallback": {"docling": deepcopy(DOCLING_NOT_RUN)},
        "error": None,
    }


def parse_sample(
    *,
    sample: dict[str, Any],
    fixtures_dir: Path,
    parser: Any,
    runtime: dict[str, Any],
) -> tuple[dict[str, Any], Any]:
    source_path = fixtures_dir / sample["file"]
    actual_hash = hashlib.sha256(source_path.read_bytes()).hexdigest()
    if actual_hash != sample["sha256"]:
        raise ValueError(f"Fixture SHA-256 mismatch for {sample['id']}: expected {sample['sha256']}, got {actual_hash}")
    rendered = render_pdf_page(source_path, page_number=sample["page_number"])
    document = parser.parse_double(rendered.image)
    validate_document(document, image_size=rendered.image.size)
    proof = assemble_proof(
        sample=sample,
        source_path=source_path,
        rendered=rendered,
        document=document,
        runtime=runtime,
    )
    return proof, draw_overlay(rendered.image, proof["postprocessed"]["blocks"])


def failure_proof(
    *,
    sample: dict[str, Any],
    fixtures_dir: Path,
    runtime: dict[str, Any],
    error: Exception,
) -> dict[str, Any]:
    response = getattr(error, "response", None)
    raw_stages = None
    raw_output = None
    if isinstance(response, dict):
        stage = getattr(error, "stage", "unknown")
        raw_stages = {stage: deepcopy(response)}
        raw_output = response.get("raw_out")
    return {
        "schema_version": 1,
        "status": "failed",
        "sample": deepcopy(sample),
        "source": {
            "path": (fixtures_dir / sample["file"]).as_posix(),
            "sha256": sample.get("sha256"),
            "page_number": sample.get("page_number"),
        },
        "runtime": deepcopy(runtime),
        "raw_output": raw_output,
        "raw_stages": raw_stages,
        "fallback": {
            "docling": {
                "activated": False,
                "result": "not_run",
                "reason": "D-F01 GPU/OS failure review required before fallback activation",
            }
        },
        "error": {"type": type(error).__name__, "message": str(error)},
    }


def proof_paths(output_dir: Path, sample_id: str) -> tuple[Path, Path]:
    if sample_id not in REQUIRED_SAMPLE_IDS:
        raise ValueError(f"Unknown P0 sample ID: {sample_id}")
    return output_dir / f"parse_{sample_id}.json", output_dir / f"overlay_{sample_id}.png"


def run_samples(
    *,
    samples: list[dict[str, Any]],
    fixtures_dir: Path,
    output_dir: Path,
    parser: Any,
    runtime: dict[str, Any],
) -> list[dict[str, Any]]:
    output_dir.mkdir(parents=True, exist_ok=True)
    results = []
    for sample in samples:
        proof_path, overlay_path = proof_paths(output_dir, sample["id"])
        overlay = None
        try:
            proof, overlay = parse_sample(
                sample=sample,
                fixtures_dir=fixtures_dir,
                parser=parser,
                runtime=runtime,
            )
        except Exception as error:
            proof = failure_proof(sample=sample, fixtures_dir=fixtures_dir, runtime=runtime, error=error)
        proof_path.write_text(json.dumps(proof, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        if overlay is not None:
            overlay.save(overlay_path, format="PNG")
        elif overlay_path.exists():
            overlay_path.unlink()
        results.append(proof)
    return results


def overall_status(results: list[dict[str, Any]]) -> int:
    return 0 if results and all(result["status"] == "passed" for result in results) else 1


def load_manifest(path: Path) -> list[dict[str, Any]]:
    samples = json.loads(path.read_text(encoding="utf-8"))["samples"]
    ids = [sample["id"] for sample in samples]
    if len(samples) != len(REQUIRED_SAMPLE_IDS) or set(ids) != REQUIRED_SAMPLE_IDS:
        raise ValueError("Parse manifest must contain exactly digital, scanned, and table samples")
    return samples


def runtime_identity() -> dict[str, Any]:
    packages = {}
    for distribution in ("nemotron-parse", "vllm", "torch", "transformers", "PyMuPDF", "Pillow"):
        try:
            packages[distribution] = version(distribution)
        except PackageNotFoundError:
            packages[distribution] = "not-installed"
    git_sha = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    return {
        "captured_at": datetime.now(UTC).isoformat(),
        "git_sha": git_sha,
        "platform": platform.platform(),
        "python": platform.python_version(),
        "packages": packages,
        "hosted_nim_calls": 0,
    }


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixtures-dir", type=Path, default=Path("tests/fixtures/parse"))
    parser.add_argument("--output-dir", type=Path, default=Path("proof/P0"))
    parser.add_argument("--base-url", default="http://127.0.0.1:8000/v1")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    samples = load_manifest(args.fixtures_dir / "manifest.json")
    runtime = runtime_identity()
    with build_parser(args.base_url) as parser:
        results = run_samples(
            samples=samples,
            fixtures_dir=args.fixtures_dir,
            output_dir=args.output_dir,
            parser=parser,
            runtime=runtime,
        )
    print(
        json.dumps(
            {
                "samples": [{"id": result["sample"]["id"], "status": result["status"]} for result in results],
                "output_dir": args.output_dir.as_posix(),
                "hosted_nim_calls": 0,
            },
            indent=2,
        )
    )
    return overall_status(results)


if __name__ == "__main__":
    raise SystemExit(main())
