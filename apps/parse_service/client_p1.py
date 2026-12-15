"""P1-T07 parser client for ten-page review.

Extends the P0 parse client to handle additional fixture types (charts, columns,
headers/footers, multilingual, mixed content). Uses the same parsing logic but
supports the P1 manifest with 7 additional samples.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from apps.parse_service.client import (
    build_parser,
    failure_proof,
    parse_sample,
    runtime_identity,
)


def load_manifest(path: Path) -> list[dict[str, Any]]:
    """Load P1 manifest with additional sample types."""
    manifest = json.loads(path.read_text(encoding="utf-8"))
    samples = manifest["samples"]
    if not samples:
        raise ValueError("P1 manifest contains no samples")
    return samples


def run_samples_p1(
    *,
    samples: list[dict[str, Any]],
    fixtures_dir: Path,
    output_dir: Path,
    parser: Any,
    runtime: dict[str, Any],
) -> list[dict[str, Any]]:
    """Parse P1 samples and generate overlays."""
    output_dir.mkdir(parents=True, exist_ok=True)
    results = []

    for sample in samples:
        sample_id = sample["id"]
        proof_path = output_dir / f"parse_{sample_id}.json"
        overlay_path = output_dir / f"overlay_{sample_id}.png"

        try:
            proof, overlay = parse_sample(
                sample=sample,
                fixtures_dir=fixtures_dir,
                parser=parser,
                runtime=runtime,
            )
        except Exception as error:
            proof = failure_proof(
                sample=sample,
                fixtures_dir=fixtures_dir,
                runtime=runtime,
                error=error,
            )
            overlay = None

        proof_path.write_text(json.dumps(proof, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

        if overlay is not None:
            overlay.save(overlay_path, format="PNG")
        elif overlay_path.exists():
            overlay_path.unlink()

        results.append(proof)

    return results


def overall_status(results: list[dict[str, Any]]) -> int:
    """Return 0 if all samples passed, 1 otherwise."""
    return 0 if results and all(r["status"] == "passed" for r in results) else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--fixtures-dir",
        type=Path,
        default=Path("tests/fixtures/parse"),
        help="Directory containing fixture PDFs",
    )
    parser.add_argument(
        "--manifest",
        type=Path,
        default=Path("tests/fixtures/parse/manifest_p1.json"),
        help="Path to P1 manifest JSON",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("proof/P1"),
        help="Directory for parse JSON and overlay outputs",
    )
    parser.add_argument(
        "--base-url",
        default="http://127.0.0.1:8000/v1",
        help="Local vLLM server URL",
    )
    args = parser.parse_args(argv)

    samples = load_manifest(args.manifest)
    runtime = runtime_identity()

    with build_parser(args.base_url) as parse_engine:
        results = run_samples_p1(
            samples=samples,
            fixtures_dir=args.fixtures_dir,
            output_dir=args.output_dir,
            parser=parse_engine,
            runtime=runtime,
        )

    print(
        json.dumps(
            {
                "samples": [{"id": r["sample"]["id"], "status": r["status"]} for r in results],
                "output_dir": args.output_dir.as_posix(),
                "hosted_nim_calls": 0,
            },
            indent=2,
        )
    )

    return overall_status(results)


if __name__ == "__main__":
    raise SystemExit(main())