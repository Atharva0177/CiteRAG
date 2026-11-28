from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import time
from datetime import datetime
from pathlib import Path

ROOT = Path("E:/RAG")
PROOF = ROOT / "proof/P0/gpu_verification_2026-11-27"
WSL = ["wsl.exe", "-d", "Ubuntu-24.04", "--"]
SMOKE = [*WSL, "storage/parse-service/venv/bin/python", "apps/parse_service/smoke_gpu.py"]


def command_text(command: list[str]) -> str:
    return subprocess.list2cmdline(command)


def main(cycle: int) -> None:
    prefix = f"run{cycle}"
    service_log = PROOF / f"{prefix}_service.log"
    probe_log = PROOF / f"{prefix}_probe.log"
    response_path = PROOF / f"{prefix}_response.json"
    result_path = PROOF / f"{prefix}_result.json"
    service_command = [*WSL, "bash", "apps/parse_service/start.sh", "serve"]
    result = {
        "cycle": cycle,
        "started": datetime.now().astimezone().isoformat(),
        "service_command": command_text(service_command),
        "hosted_nim_calls": 0,
        "image": "NVIDIA public synthetic assets/parse-demo.png",
    }

    def probe(command: list[str], label: str) -> subprocess.CompletedProcess:
        with probe_log.open("a", encoding="utf-8", newline="\n") as log:
            log.write(f"\n## {label}\n$ {command_text(command)}\n")
            log.flush()
            completed = subprocess.run(
                command,
                cwd=ROOT,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                check=False,
            )
            text = completed.stdout.decode("utf-8", errors="replace")
            log.write(text)
            if text and not text.endswith("\n"):
                log.write("\n")
            log.write(f"[{label}_exit_code={completed.returncode}]\n")
        print(f"{label}: exit {completed.returncode}", flush=True)
        return completed

    service = None
    try:
        with service_log.open("w", encoding="utf-8", newline="\n") as log:
            log.write(f"P0-T02 clean service cycle {cycle}\n")
            log.write(f"Started: {result['started']}\n")
            log.write(f"$ {command_text(service_command)}\n")
            log.flush()
            service = subprocess.Popen(
                service_command,
                cwd=ROOT,
                stdout=log,
                stderr=subprocess.STDOUT,
            )
            result["windows_wsl_pid"] = service.pid

        started = time.monotonic()
        ready = probe([*SMOKE, "wait", "--timeout", "900"], "readiness")
        result["readiness_exit_code"] = ready.returncode
        result["readiness_seconds"] = round(time.monotonic() - started, 3)
        if ready.returncode:
            raise RuntimeError("Readiness failed")

        ready_gpu = probe(["nvidia-smi.exe"], "ready_state_nvidia_smi")
        if ready_gpu.returncode:
            raise RuntimeError("Ready-state nvidia-smi failed")

        request_command = [
            *SMOKE,
            "request",
            "storage/models/Nemotron-3.5-Parse/assets/parse-demo.png",
        ]
        request_started = time.monotonic()
        with response_path.open("w", encoding="utf-8", newline="\n") as response, probe_log.open(
            "a", encoding="utf-8", newline="\n"
        ) as log:
            log.write(f"\n## request\n$ {command_text(request_command)}\n")
            log.write("stdout is stored separately in " + response_path.name + "\n")
            log.flush()
            request = subprocess.run(
                request_command,
                cwd=ROOT,
                stdout=response,
                stderr=log,
                check=False,
            )
            log.write(f"[request_exit_code={request.returncode}]\n")
        result["request_exit_code"] = request.returncode
        result["request_seconds"] = round(time.monotonic() - request_started, 3)
        print(f"request: exit {request.returncode}", flush=True)
        if request.returncode:
            raise RuntimeError("Inference request failed")

        body = json.loads(response_path.read_text(encoding="utf-8"))
        raw = body["choices"] if "choices" in body else body["raw_output"]
        if isinstance(raw, str):
            output = raw
            result["model"] = body.get("model")
            result["finish_reason"] = body.get("finish_reason")
            result["usage"] = body.get("usage")
        else:
            raise RuntimeError("Unexpected response envelope")
        result["raw_chars"] = len(output)
        result["raw_sha256"] = hashlib.sha256(output.encode("utf-8")).hexdigest()
        result["response_file"] = response_path.name
        if result["model"] != "nemotron-parse" or result["finish_reason"] != "stop":
            raise RuntimeError("Inference response did not meet smoke contract")

        stop = probe(
            [*WSL, "python3.12", "/mnt/e/RAG/storage/stop_p0_parse_service.py"],
            "verified_sigterm_and_post_shutdown_nvidia_smi",
        )
        result["stop_exit_code"] = stop.returncode
        service_return = service.wait(timeout=60)
        result["service_exit_code"] = service_return
        with service_log.open("a", encoding="utf-8", newline="\n") as log:
            log.write(f"\n[service_exit_code={service_return}]\n")
        with probe_log.open("a", encoding="utf-8", newline="\n") as log:
            log.write(f"[service_exit_code={service_return}]\n")
        print(f"service: exit {service_return}", flush=True)
        if stop.returncode or service_return:
            raise RuntimeError("Service shutdown was not clean")

        final_gpu = probe(
            [
                "nvidia-smi.exe",
                "--query-gpu=memory.used,memory.total",
                "--format=csv,noheader",
            ],
            "final_memory_query",
        )
        result["final_memory"] = final_gpu.stdout.decode("utf-8", errors="replace").strip()
        result["status"] = "passed"
    except Exception as exc:
        result["status"] = "failed"
        result["error"] = f"{type(exc).__name__}: {exc}"
        if service is not None and service.poll() is None:
            probe(
                [*WSL, "python3.12", "/mnt/e/RAG/storage/stop_p0_parse_service.py"],
                "failure_cleanup_sigterm",
            )
            result["cleanup_service_exit_code"] = service.wait(timeout=60)
        raise
    finally:
        result["finished"] = datetime.now().astimezone().isoformat()
        result_path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(result, indent=2), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--cycle", type=int, choices=(1, 2), required=True)
    arguments = parser.parse_args()
    main(arguments.cycle)
