#!/usr/bin/env python
"""On-demand supervisor for the local NVFP4 vLLM model servers (D-P4-05).

Starts a model server only when a run needs it and stops it afterwards, so
the 12GB RTX 5070 never holds two full-size servers at once. Each role maps
to a loopback vLLM server inside WSL2:

    embed   port 8001  scripts/start_embed.sh   (storage/embed-service/venv,  vllm 0.32.0)
    rerank  port 8002  scripts/start_rerank.sh  (storage/rerank-service/venv, vllm 0.34.0)

Commands:
    ensure <role>   start if not healthy; poll /health until ready (default 1500s)
    stop <role>     kill the server (no-op if not running)
    status <role>   print running|stopped + exit code (0 running, 1 stopped)

Runners call ``ensure`` at start and ``stop`` in a finally block. Servers are
memory-tuned to coexist on the 12GB GPU (embed 0.45/1024ctx ≈ 5.5GB budget,
rerank 0.4/4096ctx ≈ 5.7GB weights-dominated; D-P4-05 measured); the
rerank-inclusive grid only needs rerank up (query vectors are cached).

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
# First boot measured at ~690s (5GB NVFP4 load + FlashInfer kernel build),
# so the wait window must clear that with headroom.
HEALTH_TIMEOUT_S = 1500.0
POLL_INTERVAL_S = 5.0
# The detached wsl.exe launch can take several seconds to spawn the WSL-side
# process — and a cold WSL VM boot (after an idle shutdown) measured over
# five minutes before the server process appeared. Fail-fast must not fire
# inside this window.
SPAWN_GRACE_S = 300.0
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


def _server_process_alive(role: str) -> bool:
    """True when the WSL-side script or vllm process for ``role`` exists.

    Match BOTH the script phase (bash start_<role>.sh, incl. template
    generation) and the served phase (vllm cmdline carries the served model
    name) — pgrep on --port alone false-negatives during startup. Exit code
    0 = alive; anything else (1 = no match, 2+ = pgrep/wsl/VM error) is
    treated as "not confirmed alive" so callers stay conservative.
    """
    config = ROLES[role]
    return (
        subprocess.run(
            [
                "wsl.exe",
                "-d",
                WSL_DISTRO,
                "--",
                "pgrep",
                "-f",
                f"start_{role}.sh|{config['model_name']}",
            ],
            capture_output=True,
        ).returncode
        == 0
    )


def start(role: str) -> int:
    config = ROLES[role]
    if is_running(role):
        print(f"{role}: already running on port {config['port']}")
        return 0
    config["log"].parent.mkdir(parents=True, exist_ok=True)
    if _server_process_alive(role):
        # A previous launch is still starting (the 2026-12-21 incident:
        # ensure re-launched a second vllm for the same port; the duplicate
        # grabbed GPU memory and starved the next server's engine init).
        # Poll health instead of spawning another copy.
        print(f"{role}: server process already starting — waiting for /health ...")
    else:
        # Redirect INSIDE WSL: wsl.exe allocates its own PTY when launched
        # detached, so a Python-side stdout handle never sees the server output.
        wsl_log = str(config["log"]).replace("\\", "/")
        if wsl_log[1:2] == ":":
            wsl_log = "/mnt/" + wsl_log[0:1].lower() + wsl_log[2:]
        subprocess.Popen(
            [
                "wsl.exe",
                "-d",
                WSL_DISTRO,
                "--",
                "bash",
                "-lc",
                f"exec bash {config['script']} >> {wsl_log} 2>&1",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=DETACHED,
        )
        print(f"{role}: starting (log {config['log']}), waiting for /health ...")
    started = time.monotonic()
    deadline = started + HEALTH_TIMEOUT_S
    misses = 0
    while time.monotonic() < deadline:
        time.sleep(POLL_INTERVAL_S)
        if is_running(role):
            print(f"{role}: ready on port {config['port']}")
            return 0
        # fail fast if the WSL side died (bad venv path, OOM, missing model).
        # Match BOTH the script phase (bash start_<role>.sh, incl. template
        # generation) and the served phase (vllm cmdline carries the served
        # model name) — pgrep on --port alone false-negatives during startup.
        # The WSL-side spawn can lag several seconds behind the detached
        # wsl.exe launch, so a single miss proves nothing: require a grace
        # window plus three consecutive misses before declaring death.
        # pgrep exit codes: 0 = match, 1 = ran fine but no match (a real
        # miss), 2+ = pgrep/wsl/VM error — transient during a cold WSL boot,
        # so only exit 1 counts toward fail-fast.
        probe = subprocess.run(
            [
                "wsl.exe",
                "-d",
                WSL_DISTRO,
                "--",
                "pgrep",
                "-f",
                f"start_{role}.sh|{config['model_name']}",
            ],
            capture_output=True,
        )
        if probe.returncode == 1:
            misses += 1
            if misses >= 3 and time.monotonic() > started + SPAWN_GRACE_S:
                print(f"{role}: server process exited during startup — see {config['log']}", file=sys.stderr)
                return 1
        elif probe.returncode == 0:
            misses = 0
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