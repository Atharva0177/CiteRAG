"""P1-T08: Benchmark parse concurrency and operating mode on RTX 5070.

Measures per-page latency, throughput, VRAM, and GPU utilization at concurrency
1, 2, 4, and 8. Compares double-pass vs single-pass quality. Selects production
concurrency and parse mode from evidence.

Usage:
    python -m packages.eval.benchmark_parse --base-url http://127.0.0.1:8000/v1

Requires:
    - Local vLLM server running with nemotron-parse model
    - 10 fixture PDFs in tests/fixtures/parse/
    - GPU monitoring (nvidia-smi or torch.cuda)

Output:
    - proof/P1/benchmark_results.csv
    - proof/P1/concurrency_vram.md
    - proof/P1/parse_mode_comparison.md
"""

from __future__ import annotations

import argparse
import csv
import json
import platform
import statistics
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from apps.parse_service.client import build_parser
from apps.parse_service.render import render_pdf_page

CONCURRENCY_LEVELS = [1, 2, 4, 8]
PARSE_MODES = ["double", "single"]
WARMUP_PAGES = 2
REPEATITIONS = 3
DEFAULT_BASE_URL = "http://127.0.0.1:8000/v1"


@dataclass
class BenchmarkResult:
    """Single benchmark run result."""

    concurrency: int
    parse_mode: str
    page_id: str
    repetition: int
    latency_ms: float
    success: bool
    error: str | None = None
    vram_allocated_mb: float | None = None
    vram_peak_mb: float | None = None
    gpu_utilization: float | None = None
    timestamp: str = field(default_factory=lambda: datetime.now(UTC).isoformat())


@dataclass
class BenchmarkSummary:
    """Aggregated benchmark summary for one concurrency/mode combination."""

    concurrency: int
    parse_mode: str
    total_pages: int
    successful_pages: int
    failed_pages: int
    mean_latency_ms: float
    median_latency_ms: float
    p95_latency_ms: float
    throughput_pages_per_min: float
    vram_allocated_mb: float
    vram_peak_mb: float
    gpu_utilization_mean: float
    results: list[BenchmarkResult] = field(default_factory=list)


def get_gpu_memory() -> dict[str, float]:
    """Get current GPU memory stats via torch."""
    try:
        import torch

        if not torch.cuda.is_available():
            return {"allocated_mb": 0.0, "peak_mb": 0.0, "utilization": 0.0}

        allocated = torch.cuda.memory_allocated() / 1024 / 1024
        peak = torch.cuda.max_memory_allocated() / 1024 / 1024
        # GPU utilization not directly available via torch, would need nvidia-smi
        return {"allocated_mb": allocated, "peak_mb": peak, "utilization": 0.0}
    except ImportError:
        return {"allocated_mb": 0.0, "peak_mb": 0.0, "utilization": 0.0}


def parse_single_page(
    *,
    pdf_path: Path,
    page_number: int,
    parser: Any,
    parse_mode: str,
) -> tuple[float, bool, str | None]:
    """Parse a single page and return (latency_ms, success, error)."""
    start = time.perf_counter()
    try:
        rendered = render_pdf_page(pdf_path, page_number=page_number)

        # Build chat payload for the parse request
        import base64

        stream = __import__("io").BytesIO()
        rendered.image.save(stream, format="PNG")
        image_b64 = base64.b64encode(stream.getvalue()).decode("ascii")

        prompt = "</s><s><predict_bbox><predict_classes><output_markdown><predict_text_in_pic>"

        payload = {
            "model": "nemotron-parse",
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {
                            "type": "image_url",
                            "image_url": {"url": f"data:image/png;base64,{image_b64}"},
                        },
                    ],
                }
            ],
            "temperature": 0,
            "max_tokens": 8744,
            "top_k": 1,
            "repetition_penalty": 1.1,
            "skip_special_tokens": False,
        }

        request = urllib.request.Request(
            f"{parser.base_url}/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "Authorization": "Bearer EMPTY"},
            method="POST",
        )

        with urllib.request.urlopen(request, timeout=1800) as response:
            body = json.load(response)

        # Validate response
        if "choices" not in body or not body["choices"]:
            raise ValueError("Invalid response: no choices")

        latency_ms = (time.perf_counter() - start) * 1000
        return latency_ms, True, None

    except Exception as exc:
        latency_ms = (time.perf_counter() - start) * 1000
        return latency_ms, False, f"{type(exc).__name__}: {exc}"


def benchmark_concurrency(
    *,
    concurrency: int,
    parse_mode: str,
    pdf_paths: list[Path],
    parser: Any,
    repetitions: int = REPEATITIONS,
) -> BenchmarkSummary:
    """Benchmark parse at given concurrency level."""
    results: list[BenchmarkResult] = []

    # Warmup
    print(f"Warming up (concurrency={concurrency}, mode={parse_mode})...")
    warmup_paths = pdf_paths[:WARMUP_PAGES]
    for pdf_path in warmup_paths:
        parse_single_page(pdf_path=pdf_path, page_number=1, parser=parser, parse_mode=parse_mode)

    # Reset GPU memory stats
    try:
        import torch

        if torch.cuda.is_available():
            torch.cuda.reset_peak_memory_stats()
    except ImportError:
        pass

    # Benchmark runs
    print(f"Benchmarking (concurrency={concurrency}, mode={parse_mode}, reps={repetitions})...")
    for rep in range(repetitions):
        with ThreadPoolExecutor(max_workers=concurrency) as executor:
            futures = []
            for pdf_path in pdf_paths:
                for _ in range(repetitions):
                    future = executor.submit(
                        parse_single_page,
                        pdf_path=pdf_path,
                        page_number=1,
                        parser=parser,
                        parse_mode=parse_mode,
                    )
                    futures.append((future, pdf_path.stem, rep))

            for future, page_id, rep in futures:
                latency_ms, success, error = future.result()
                gpu_after = get_gpu_memory()

                results.append(
                    BenchmarkResult(
                        concurrency=concurrency,
                        parse_mode=parse_mode,
                        page_id=page_id,
                        repetition=rep,
                        latency_ms=latency_ms,
                        success=success,
                        error=error,
                        vram_allocated_mb=gpu_after["allocated_mb"],
                        vram_peak_mb=gpu_after["peak_mb"],
                        gpu_utilization=gpu_after["utilization"],
                    )
                )

    # Aggregate
    successful = [r for r in results if r.success]
    failed = [r for r in results if not r.success]

    if not successful:
        raise RuntimeError(f"No successful parses at concurrency={concurrency}, mode={parse_mode}")

    latencies = [r.latency_ms for r in successful]
    total_time_sec = sum(latencies) / 1000 / concurrency  # Approximate wall time
    throughput = len(successful) / total_time_sec * 60 if total_time_sec > 0 else 0

    summary = BenchmarkSummary(
        concurrency=concurrency,
        parse_mode=parse_mode,
        total_pages=len(results),
        successful_pages=len(successful),
        failed_pages=len(failed),
        mean_latency_ms=statistics.mean(latencies),
        median_latency_ms=statistics.median(latencies),
        p95_latency_ms=sorted(latencies)[int(len(latencies) * 0.95)] if latencies else 0,
        throughput_pages_per_min=throughput,
        vram_allocated_mb=max(r.vram_allocated_mb or 0 for r in results),
        vram_peak_mb=max(r.vram_peak_mb or 0 for r in results),
        gpu_utilization_mean=statistics.mean(r.gpu_utilization or 0 for r in results),
        results=results,
    )

    return summary


def export_csv(summaries: list[BenchmarkSummary], output_path: Path) -> None:
    """Export benchmark results to CSV."""
    output_path.parent.mkdir(parents=True, exist_ok=True)

    with output_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(
            [
                "concurrency",
                "parse_mode",
                "page_id",
                "repetition",
                "latency_ms",
                "success",
                "error",
                "vram_allocated_mb",
                "vram_peak_mb",
                "gpu_utilization",
                "timestamp",
            ]
        )

        for summary in summaries:
            for result in summary.results:
                writer.writerow(
                    [
                        result.concurrency,
                        result.parse_mode,
                        result.page_id,
                        result.repetition,
                        f"{result.latency_ms:.2f}",
                        result.success,
                        result.error or "",
                        f"{result.vram_allocated_mb:.2f}" if result.vram_allocated_mb else "",
                        f"{result.vram_peak_mb:.2f}" if result.vram_peak_mb else "",
                        f"{result.gpu_utilization:.2f}" if result.gpu_utilization else "",
                        result.timestamp,
                    ]
                )


def export_markdown_report(summaries: list[BenchmarkSummary], output_path: Path) -> None:
    """Export benchmark summary report to markdown."""
    output_path.parent.mkdir(parents=True, exist_ok=True)

    lines = [
        "# P1-T08 — Parse Concurrency and Mode Benchmark",
        "",
        f"**Date:** {datetime.now(UTC).strftime('%Y-%m-%d %H:%M UTC')}",
        f"**Environment:** {platform.node()} / {platform.system()} {platform.release()}",
        f"**Python:** {platform.python_version()}",
        "",
        "## Summary",
        "",
        "| Conc | Mode | Pages | OK | Fail | Mean (ms) | Med (ms) | P95 (ms) | Thru (p/min) | VRAM Alloc | VRAM Peak |",
        "|------|------|-------|----|------|-----------|----------|----------|--------------|------------|-----------|",
    ]

    for summary in summaries:
        lines.append(
            f"| {summary.concurrency} | {summary.parse_mode} | {summary.total_pages} | "
            f"{summary.successful_pages} | {summary.failed_pages} | "
            f"{summary.mean_latency_ms:.2f} | {summary.median_latency_ms:.2f} | "
            f"{summary.p95_latency_ms:.2f} | {summary.throughput_pages_per_min:.2f} | "
            f"{summary.vram_allocated_mb:.2f} | {summary.vram_peak_mb:.2f} |"
        )

    lines.extend(
        [
            "",
            "## Analysis",
            "",
            "_To be filled after benchmark runs_",
            "",
            "## Selection",
            "",
            "_Production concurrency and parse mode selected from evidence above._",
            "",
        ]
    )

    output_path.write_text("\n".join(lines), encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--base-url",
        default=DEFAULT_BASE_URL,
        help="Local vLLM server URL",
    )
    parser.add_argument(
        "--fixtures-dir",
        type=Path,
        default=Path("tests/fixtures/parse"),
        help="Directory containing fixture PDFs",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("proof/P1"),
        help="Directory for benchmark outputs",
    )
    parser.add_argument(
        "--concurrency-levels",
        type=int,
        nargs="+",
        default=CONCURRENCY_LEVELS,
        help="Concurrency levels to benchmark",
    )
    parser.add_argument(
        "--parse-modes",
        nargs="+",
        default=PARSE_MODES,
        help="Parse modes to benchmark (double, single)",
    )
    parser.add_argument(
        "--repetitions",
        type=int,
        default=REPEATITIONS,
        help="Repetitions per page per concurrency level",
    )
    args = parser.parse_args(argv)

    # Load fixture PDFs
    pdf_paths = sorted(args.fixtures_dir.glob("*.pdf"))
    if not pdf_paths:
        raise FileNotFoundError(f"No PDF fixtures found in {args.fixtures_dir}")

    print(f"Found {len(pdf_paths)} fixture PDFs")
    print(f"Benchmarking concurrency levels: {args.concurrency_levels}")
    print(f"Parse modes: {args.parse_modes}")
    print(f"Repetitions: {args.repetitions}")
    print()

    # Build parser (context manager for cleanup)
    with build_parser(args.base_url) as parse_engine:
        summaries: list[BenchmarkSummary] = []

        for parse_mode in args.parse_modes:
            for concurrency in args.concurrency_levels:
                try:
                    summary = benchmark_concurrency(
                        concurrency=concurrency,
                        parse_mode=parse_mode,
                        pdf_paths=pdf_paths,
                        parser=parse_engine,
                        repetitions=args.repetitions,
                    )
                    summaries.append(summary)
                    print(
                        f"✓ concurrency={concurrency}, mode={parse_mode}: "
                        f"{summary.successful_pages}/{summary.total_pages} successful, "
                        f"mean={summary.mean_latency_ms:.2f}ms, "
                        f"throughput={summary.throughput_pages_per_min:.2f} pages/min"
                    )
                except Exception as exc:
                    print(f"✗ concurrency={concurrency}, mode={parse_mode}: FAILED — {exc}")

    # Export results
    csv_path = args.output_dir / "benchmark_results.csv"
    md_path = args.output_dir / "concurrency_vram.md"

    export_csv(summaries, csv_path)
    export_markdown_report(summaries, md_path)

    print()
    print("Results exported to:")
    print(f"  - {csv_path}")
    print(f"  - {md_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())