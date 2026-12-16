"""P1-T08: Benchmark parse concurrency and operating mode on RTX 5070.

Measures per-page latency, throughput, and VRAM at concurrency 1, 2, 4, 8 via
direct HTTP against the local vLLM server. Compares single-pass (one full-page
request) against double-pass (nemotron_parse DocumentParser fullpage+crop+merge)
for quality and latency. Selects production concurrency and parse mode from
evidence.

Usage (from repo root, in an env with pymupdf + nemotron_parse):
    python -m packages.eval.benchmark_parse --base-url http://127.0.0.1:8000/v1

Requires:
    - Local vLLM server running with nemotron-parse (apps/parse_service/start.sh)
    - Fixture PDFs in tests/fixtures/parse/
    - nvidia-smi available for VRAM sampling

Output:
    - proof/P1/benchmark_results.csv
    - proof/P1/concurrency_vram.md
    - proof/P1/parse_mode_comparison.md
"""

from __future__ import annotations

import argparse
import base64
import csv
import json
import platform
import shutil
import statistics
import subprocess
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path
from typing import Any

from apps.parse_service.render import render_pdf_page

CONCURRENCY_LEVELS = [1, 2, 4, 8]
WARMUP_PAGES = 2
REPEATITIONS = 3
DEFAULT_BASE_URL = "http://127.0.0.1:8000/v1"
TASK_PROMPT = "</s><s><predict_bbox><predict_classes><output_markdown><predict_text_in_pic>"


@dataclass
class BenchmarkResult:
    """Single benchmark run result."""

    concurrency: int
    mode: str
    page_id: str
    repetition: int
    latency_ms: float
    success: bool
    error: str | None = None
    vram_used_mb: float | None = None
    timestamp: str = field(default_factory=lambda: datetime.now(UTC).isoformat())


@dataclass
class BenchmarkSummary:
    """Aggregated benchmark summary for one concurrency level."""

    concurrency: int
    total_requests: int
    successful: int
    failed: int
    wall_time_sec: float
    mean_latency_ms: float
    median_latency_ms: float
    p95_latency_ms: float
    throughput_pages_per_min: float
    vram_mean_mb: float
    vram_peak_mb: float
    results: list[BenchmarkResult] = field(default_factory=list)


def gpu_memory_used_mb() -> float:
    """Sample current GPU memory used via nvidia-smi (server is a separate process)."""
    nvidia_smi = shutil.which("nvidia-smi")
    if not nvidia_smi:
        return 0.0
    try:
        out = subprocess.run(
            [nvidia_smi, "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        )
        return float(out.stdout.strip().splitlines()[0])
    except (subprocess.SubprocessError, ValueError, IndexError):
        return 0.0


def build_chat_payload(image_bytes: bytes, max_tokens: int = 8744) -> dict:
    """Build the exact parse chat payload (P0-T03 contract)."""
    encoded = base64.b64encode(image_bytes).decode("ascii")
    return {
        "model": "nemotron-parse",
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


def http_parse_page(
    *,
    pdf_path: Path,
    page_number: int,
    base_url: str,
) -> tuple[float, bool, str | None, dict[str, Any] | None]:
    """Render + send one full-page parse request. Returns (latency_ms, ok, error, body)."""
    start = time.perf_counter()
    try:
        rendered = render_pdf_page(pdf_path, page_number=page_number)
        stream = BytesIO()
        rendered.image.save(stream, format="PNG")
        payload = build_chat_payload(stream.getvalue())
        request = urllib.request.Request(
            f"{base_url}/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "Authorization": "Bearer EMPTY"},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=1800) as response:
            body = json.load(response)
        if "choices" not in body or not body["choices"]:
            raise ValueError("Invalid response: no choices")
        latency_ms = (time.perf_counter() - start) * 1000
        return latency_ms, True, None, body
    except Exception as exc:  # noqa: BLE001 - benchmark records all failures
        latency_ms = (time.perf_counter() - start) * 1000
        return latency_ms, False, f"{type(exc).__name__}: {exc}", None


def benchmark_concurrency(
    *,
    concurrency: int,
    pdf_paths: list[Path],
    base_url: str,
    repetitions: int,
) -> BenchmarkSummary:
    """Benchmark single-pass full-page requests at one concurrency level."""
    # Warmup (excluded from results)
    print(f"  warmup (concurrency={concurrency})...", flush=True)
    for pdf_path in pdf_paths[:WARMUP_PAGES]:
        http_parse_page(pdf_path=pdf_path, page_number=1, base_url=base_url)

    results: list[BenchmarkResult] = []
    vram_samples: list[float] = []

    print(f"  running (concurrency={concurrency}, reps={repetitions})...", flush=True)
    wall_start = time.perf_counter()
    for rep in range(repetitions):
        with ThreadPoolExecutor(max_workers=concurrency) as executor:
            futures = {
                executor.submit(
                    http_parse_page,
                    pdf_path=pdf_path,
                    page_number=1,
                    base_url=base_url,
                ): (pdf_path.stem, rep)
                for pdf_path in pdf_paths
            }
            for future, (page_id, rep_idx) in futures.items():
                latency_ms, success, error, _body = future.result()
                vram = gpu_memory_used_mb()
                vram_samples.append(vram)
                results.append(
                    BenchmarkResult(
                        concurrency=concurrency,
                        mode="single",
                        page_id=page_id,
                        repetition=rep_idx,
                        latency_ms=latency_ms,
                        success=success,
                        error=error,
                        vram_used_mb=vram,
                    )
                )
    wall_time_sec = time.perf_counter() - wall_start

    successful = [r for r in results if r.success]
    failed = [r for r in results if not r.success]
    latencies = [r.latency_ms for r in successful]
    sorted_lat = sorted(latencies)
    p95 = sorted_lat[max(0, min(len(sorted_lat) - 1, int(len(sorted_lat) * 0.95) - 1))] if sorted_lat else 0.0

    return BenchmarkSummary(
        concurrency=concurrency,
        total_requests=len(results),
        successful=len(successful),
        failed=len(failed),
        wall_time_sec=wall_time_sec,
        mean_latency_ms=statistics.mean(latencies) if latencies else 0.0,
        median_latency_ms=statistics.median(latencies) if latencies else 0.0,
        p95_latency_ms=p95,
        throughput_pages_per_min=len(successful) / wall_time_sec * 60 if wall_time_sec > 0 else 0.0,
        vram_mean_mb=statistics.mean(vram_samples) if vram_samples else 0.0,
        vram_peak_mb=max(vram_samples) if vram_samples else 0.0,
        results=results,
    )


def benchmark_double_pass(
    *,
    pdf_paths: list[Path],
    base_url: str,
) -> list[dict[str, Any]]:
    """Compare single-pass vs double-pass (DocumentParser) quality + latency, serially."""
    try:
        from nemotron_parse.inference import DocumentParser, GenerationSettings
    except ImportError:
        print("  nemotron_parse unavailable; skipping double-pass comparison", flush=True)
        return []

    from apps.parse_service.client import MODEL, PARSE_SAMPLING, LocalVLLMBackend

    settings = GenerationSettings(**PARSE_SAMPLING)
    parser = DocumentParser(
        backend=LocalVLLMBackend(base_url),
        model=MODEL,
        fullpage=settings,
        crop=settings,
        merge_policy="alternatives",
    )

    comparisons: list[dict[str, Any]] = []
    for pdf_path in pdf_paths:
        page_id = pdf_path.stem
        # Single pass (raw HTTP, full page only)
        single_ms, single_ok, single_err, single_body = http_parse_page(
            pdf_path=pdf_path, page_number=1, base_url=base_url
        )
        # Double pass (DocumentParser: fullpage + crop + merge)
        double_start = time.perf_counter()
        double_ok = False
        double_err: str | None = None
        double_blocks = 0
        try:
            rendered = render_pdf_page(pdf_path, page_number=1)
            document = parser.parse_double(rendered.image)
            blocks = document.get("blocks", [])
            double_blocks = len(blocks)
            double_ok = True
        except Exception as exc:  # noqa: BLE001 - benchmark records all failures
            double_err = f"{type(exc).__name__}: {exc}"
        double_ms = (time.perf_counter() - double_start) * 1000

        single_text_len = 0
        if single_body:
            content = single_body["choices"][0]["message"].get("content") or ""
            single_text_len = len(content)

        comparisons.append(
            {
                "page_id": page_id,
                "single_latency_ms": round(single_ms, 1),
                "single_ok": single_ok,
                "single_error": single_err,
                "single_raw_chars": single_text_len,
                "double_latency_ms": round(double_ms, 1),
                "double_ok": double_ok,
                "double_error": double_err,
                "double_blocks": double_blocks,
            }
        )
        print(
            f"  {page_id}: single={single_ms:.0f}ms ok={single_ok} | "
            f"double={double_ms:.0f}ms ok={double_ok} blocks={double_blocks}",
            flush=True,
        )

    return comparisons


def export_csv(summaries: list[BenchmarkSummary], output_path: Path) -> None:
    """Export benchmark results to CSV."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(
            [
                "concurrency",
                "mode",
                "page_id",
                "repetition",
                "latency_ms",
                "success",
                "error",
                "vram_used_mb",
                "timestamp",
            ]
        )
        for summary in summaries:
            for r in summary.results:
                writer.writerow(
                    [
                        r.concurrency,
                        r.mode,
                        r.page_id,
                        r.repetition,
                        f"{r.latency_ms:.2f}",
                        r.success,
                        r.error or "",
                        f"{r.vram_used_mb:.1f}" if r.vram_used_mb is not None else "",
                        r.timestamp,
                    ]
                )


def export_markdown_report(
    summaries: list[BenchmarkSummary],
    comparisons: list[dict[str, Any]],
    output_path: Path,
) -> None:
    """Export benchmark summary report to markdown."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        "# P1-T08 — Parse Concurrency and VRAM Benchmark",
        "",
        f"**Date:** {datetime.now(UTC).strftime('%Y-%m-%d %H:%M UTC')}",
        f"**Host:** {platform.node()} / {platform.system()} {platform.release()}",
        f"**Python:** {platform.python_version()}",
        "**GPU:** RTX 5070 12 GB (nvidia-smi sampling)",
        "",
        "## Concurrency results (single-pass full-page requests)",
        "",
        "| Conc | Reqs | OK | Fail | Wall (s) | Mean | Med | P95 | Thru | VRAM avg | VRAM peak |",
        "|------|------|----|------|----------|------|-----|-----|------|----------|-----------|",
    ]
    for s in summaries:
        lines.append(
            f"| {s.concurrency} | {s.total_requests} | {s.successful} | {s.failed} | "
            f"{s.wall_time_sec:.1f} | {s.mean_latency_ms:.0f} | {s.median_latency_ms:.0f} | "
            f"{s.p95_latency_ms:.0f} | {s.throughput_pages_per_min:.1f} | "
            f"{s.vram_mean_mb:.0f} | {s.vram_peak_mb:.0f} |"
        )
    lines.extend(
        [
            "",
            "## Double-pass vs single-pass (serial, per page)",
            "",
        ]
    )
    if comparisons:
        lines.extend(
            [
                "| Page | Single (ms) | OK | Raw chars | Double (ms) | OK | Blocks |",
                "|------|-------------|----|-----------|-------------|----|--------|",
            ]
        )
        for c in comparisons:
            lines.append(
                f"| {c['page_id']} | {c['single_latency_ms']:.0f} | {c['single_ok']} | "
                f"{c['single_raw_chars']} | {c['double_latency_ms']:.0f} | {c['double_ok']} | "
                f"{c['double_blocks']} |"
            )
    else:
        lines.append("_nemotron_parse unavailable; double-pass comparison skipped._")
    lines.extend(
        [
            "",
            "## Analysis",
            "",
            "_Filled after runs; selection rationale in proof/P1/parse_mode_comparison.md._",
            "",
        ]
    )
    output_path.write_text("\n".join(lines), encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL)
    parser.add_argument("--fixtures-dir", type=Path, default=Path("tests/fixtures/parse"))
    parser.add_argument("--output-dir", type=Path, default=Path("proof/P1"))
    parser.add_argument("--concurrency-levels", type=int, nargs="+", default=CONCURRENCY_LEVELS)
    parser.add_argument("--repetitions", type=int, default=REPEATITIONS)
    parser.add_argument("--skip-mode-comparison", action="store_true")
    args = parser.parse_args(argv)

    pdf_paths = sorted(args.fixtures_dir.glob("*.pdf"))
    if not pdf_paths:
        raise FileNotFoundError(f"No PDF fixtures found in {args.fixtures_dir}")

    print(f"Found {len(pdf_paths)} fixture PDFs", flush=True)
    print(f"Concurrency levels: {args.concurrency_levels}", flush=True)
    print(f"Repetitions per level: {args.repetitions}", flush=True)

    summaries: list[BenchmarkSummary] = []
    for concurrency in args.concurrency_levels:
        try:
            summary = benchmark_concurrency(
                concurrency=concurrency,
                pdf_paths=pdf_paths,
                base_url=args.base_url,
                repetitions=args.repetitions,
            )
            summaries.append(summary)
            print(
                f"  done: {summary.successful}/{summary.total_requests} ok, "
                f"mean={summary.mean_latency_ms:.0f}ms, "
                f"thru={summary.throughput_pages_per_min:.1f} p/min, "
                f"vram_peak={summary.vram_peak_mb:.0f} MiB",
                flush=True,
            )
        except Exception as exc:  # noqa: BLE001 - benchmark records failures
            print(f"  FAILED at concurrency={concurrency}: {exc}", flush=True)

    comparisons: list[dict[str, Any]] = []
    if not args.skip_mode_comparison:
        print("Double-pass vs single-pass comparison...", flush=True)
        comparisons = benchmark_double_pass(pdf_paths=pdf_paths, base_url=args.base_url)

    csv_path = args.output_dir / "benchmark_results.csv"
    md_path = args.output_dir / "concurrency_vram.md"
    export_csv(summaries, csv_path)
    export_markdown_report(summaries, comparisons, md_path)

    print()
    print("Results exported to:")
    print(f"  - {csv_path}")
    print(f"  - {md_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())