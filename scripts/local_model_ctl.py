#!/usr/bin/env python
"""On-demand supervisor for the local NVFP4 vLLM model servers (D-P4-05).

Starts a model server only when a run needs it and stops it afterwards, so
the 12GB RTX 5070 never holds two full-size servers at once. Each role maps
to a loopback vLLM server inside WSL2:

    embed   port 8001  scripts/start_embed.sh   (storage/embed-service/venv,  vllm 0.32.0)
    rerank  port 8002  scripts/start_rerank.sh  (storage/rerank-service/venv, vllm 0.34.0)

Commands:
    ensure <role>   start if not healthy; poll /health until ready (default 600s)
    stop <role>     kill the server (no-op if not running)
    status <role>   print running|stopped + exit code (0 running, 1 stopped)

Runners call ``ensure`` at start and ``stop`` in a finally block. Servers are
memory-tuned (gpu-mem-util 0.4) so embed+rerank can coexist when both are
needed (e.g. the P4-T08 corpus re-run); the rerank-inclusive grid only needs
rerank up (query vectors are cached).

Stdlib only. Run from the repo root with the cv conda env python.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

ROLES = {
    "embed": {
        "port": 8001,
        "script": "/mnt/e/RAG/scripts/start_embed.sh",
        "log": REPO_ROOT / "storage" / "embed-service" / "server.log",
        "model_name": "nemotron-3.5-embed-8b-local",
    },
    "rerank": {
        "port": 8002,
        "script": "/mnt/e/RAG/scripts/start_rerank.sh",
        "log": REPO_ROOT / "storage" / "rerank-service" / "server.log",
        "model_name": "nemotron-3.5-rerank-8b-local",
    },
}

WSL_DISTRO = "Ubuntu-24.04"
HEALTH_TIMEOUT_S = 600.0
POLL_INTERVAL_S = 5.0
DETACHED = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP


def health_url(role: str) -> str:
    return f"http://127.0.0.1:{ROLES[role]['port']}/health"


def is_running(role: str, timeout: float = 3.0) -> bool:
    try:
        with urllib.request.urlopen(health_url(role), timeout=timeout) as response:
            return 200 <= response.status < 300
    except (urllib.error.URLError, OSError, ValueError):
        return False


def _wsl(args: list[str]) -> int:
    return subprocess.call(["wsl.exe", "-d", WSL_DISTRO, "--", *args])


def start(role: str) -> int:
    config = ROLES[role]
    if is_running(role):
        print(f"{role}: already running on port {config['port']}")
        return 0
    config["log"].parent.mkdir(parents=True, exist_ok=True)
    log = open(config["log"], "ab")
    try:
        subprocess.Popen(
            ["wsl.exe", "-d", WSL_DISTRO, "--", "bash", config["script"]],
            stdout=log,
            stderr=subprocess.STDOUT,
            creationflags=DETACHED,
        )
    finally:
        log.close()
    print(f"{role}: starting (log {config['log']}), waiting for /health ...")
    deadline = time.monotonic() + HEALTH_TIMEOUT_S
    while time.monotonic() < deadline:
        time.sleep(POLL_INTERVAL_S)
        if is_running(role):
            print(f"{role}: ready on port {config['port']}")
            return 0
        # fail fast if the WSL side died (bad venv path, OOM, missing model)
        if subprocess.run(
            ["wsl.exe", "-d", WSL_DISTRO, "--", "pgrep", "-f", f"--port {config['port']}"],
            capture_output=True,
        ).returncode != 0:
            print(f"{role}: server process exited during startup — see {config['log']}", file=sys.stderr)
            return 1
    print(f"{role}: not healthy after {HEALTH_TIMEOUT_S:.0f}s — see {config['log']}", file=sys.stderr)
    return 1


def stop(role: str) -> int:
    config = ROLES[role]
    if not is_running(role, timeout=2.0):
        print(f"{role}: not running")
        return 0
    # kill by port so embed and rerank never cross-fire; `|| true` keeps the
    # already-dead case a no-op
    code = _wsl(["bash", "-lc", f"pkill -f -- '--port {config['port']}' || true"])
    for _ in range(10):
        time.sleep(1.0)
        if not is_running(role, timeout=2.0):
            print(f"{role}: stopped")
            return 0
    print(f"{role}: still running after pkill (wsl exit {code})", file=sys.stderr)
    return 1


def status(role: str) -> int:
    config = ROLES[role]
    if is_running(role):
        print(f"{role}: running on port {config['port']} ({config['model_name']})")
        return 0
    print(f"{role}: stopped")
    return 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=("ensure", "stop", "status"))
    parser.add_argument("role", choices=tuple(ROLES))
    args = parser.parse_args(argv)
    handlers = {"ensure": start, "stop": stop, "status": status}
    return handlers[args.command](args.role)


if __name__ == "__main__":
    raise SystemExit(main())