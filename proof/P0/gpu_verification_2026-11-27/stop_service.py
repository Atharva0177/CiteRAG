from __future__ import annotations

import os
import signal
import subprocess
import time
from pathlib import Path

PYTHON = "/mnt/e/RAG/storage/parse-service/venv/bin/python"
VLLM = "/mnt/e/RAG/storage/parse-service/venv/bin/vllm"
MODEL = "/mnt/e/RAG/storage/models/Nemotron-3.5-Parse"


def matching_services() -> list[tuple[int, list[str]]]:
    matches = []
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            args = (entry / "cmdline").read_bytes().split(b"\0")
            args = [arg.decode("utf-8") for arg in args if arg]
        except (FileNotFoundError, PermissionError, ProcessLookupError):
            continue
        if len(args) < 3 or args[:3] != [PYTHON, VLLM, "serve"]:
            continue
        if MODEL not in args:
            continue
        if "--host" not in args or args[args.index("--host") + 1] != "127.0.0.1":
            continue
        if "--port" not in args or args[args.index("--port") + 1] != "8000":
            continue
        matches.append((int(entry.name), args))
    return matches


matches = matching_services()
if len(matches) != 1:
    raise SystemExit(f"Refusing SIGTERM: expected one validated parser API process, found {len(matches)}")

pid, args = matches[0]
print(f"Validated parser API PID: {pid}")
print("Command: " + " ".join(args), flush=True)
os.kill(pid, signal.SIGTERM)
print(f"Sent SIGTERM to parser API PID {pid}", flush=True)

deadline = time.monotonic() + 90
while time.monotonic() < deadline:
    if not Path(f"/proc/{pid}").exists():
        break
    time.sleep(1)
else:
    raise SystemExit(f"Parser API PID {pid} did not exit within 90 seconds")

print(f"Parser API PID {pid} exited", flush=True)
remaining = matching_services()
print(f"Remaining validated parser API processes: {len(remaining)}", flush=True)
if remaining:
    raise SystemExit("Parser API process remains after SIGTERM")

print("Post-shutdown nvidia-smi:", flush=True)
subprocess.run(["nvidia-smi"], check=True)
