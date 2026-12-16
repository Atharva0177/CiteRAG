"""Replay five synthetic NIM roles by default; live use is a separate explicit procedure."""

from __future__ import annotations

import argparse
import os
import platform
import subprocess
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path

from apps.api.config import ConfigurationError, Settings, load_settings
from apps.api.hosted_calls import HostedCallError
from apps.api.nim_gateway.contracts import ContractError, load_contracts
from apps.api.nim_gateway.evidence import write_live_report, write_role_result
from apps.api.nim_gateway.gateway import run_primary_roles
from apps.api.nim_gateway.transport import (
    LIVE_REASON,
    FixtureSender,
    HttpxSender,
    assert_p0_t04_live_allowed,
)
from apps.api.observability import redact

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests/fixtures/nim"
LIVE_SETTINGS_ROOT = ROOT / "storage"
LIVE_OUTPUT = ROOT / "proof/P0/mistral_model_responses"
LIVE_REPORT = ROOT / "proof/P0/mistral_hosted_smoke.md"
OFFLINE_LOG = ROOT / "proof/P0/mistral_offline_check.log"
REPLAY_LOG = ROOT / "proof/P0/mistral_replay.log"
OFFLINE_COMMAND = (
    "set -o pipefail; conda run -n cv python scripts/check.py 2>&1 | tee proof/P0/mistral_offline_check.log"
)
REPLAY_COMMAND = (
    "set -o pipefail; conda run -n cv python -m apps.api.smoke_models 2>&1 | tee proof/P0/mistral_replay.log"
)
LIVE_COMMAND = (
    "CITERAG_ALLOW_LIVE_NIM=true "
    "CITERAG_LIVE_CALL_REASON='P0-T04 provider availability and contract validation' "
    "conda run -n cv python -m apps.api.smoke_models --live --settings storage/p0-t04-live.yaml"
)
OFFLINE_SUCCESS = "Offline checks passed; no hosted model procedure was invoked."
REPLAY_SUCCESS = "Offline replay passed; five roles; zero hosted calls."


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="run the separately authorized five-primary-call procedure")
    parser.add_argument("--settings", type=Path, default=ROOT / "config/settings.yaml")
    return parser


def _secrets(settings: Settings) -> tuple[str, ...]:
    return (settings.nim_api_key,) if settings.nim_api_key else ()


def _print_summary(results) -> None:
    for result in results:
        print(f"{result.contract.role}: {result.outcome}")


def _git_sha() -> str:
    return subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=ROOT, check=True, capture_output=True, text=True
    ).stdout.strip()


def _git_dirty() -> bool:
    result = subprocess.run(
        ["git", "status", "--porcelain"], cwd=ROOT, check=True, capture_output=True, text=True
    )
    return bool(result.stdout.strip())


def _runtime() -> dict[str, object]:
    dependencies = {
        name: version(name)
        for name in ["anyio", "certifi", "h11", "httpcore", "httpx", "idna", "PyYAML", "typing_extensions"]
    }
    return {
        "generated_at": datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
        "git_sha": _git_sha(),
        "git_dirty": _git_dirty(),
        "python": platform.python_version(),
        "platform": f"{platform.system()} {platform.release()}",
        "dependencies": dependencies,
    }


def _read_successful_logs() -> tuple[str, str]:
    offline = OFFLINE_LOG.read_text(encoding="utf-8") if OFFLINE_LOG.is_file() else ""
    replay = REPLAY_LOG.read_text(encoding="utf-8") if REPLAY_LOG.is_file() else ""
    if OFFLINE_SUCCESS not in offline:
        raise ValueError(f"Missing successful offline check evidence in {OFFLINE_LOG}")
    if REPLAY_SUCCESS not in replay or not all(
        f"{role}: passed" in replay for role in ["embed", "rerank", "rewrite", "answer", "verify"]
    ):
        raise ValueError(f"Missing successful five-role replay evidence in {REPLAY_LOG}")
    return offline, replay


def _load_live_settings(path: Path) -> Settings:
    resolved = path.resolve()
    if not resolved.is_relative_to(LIVE_SETTINGS_ROOT.resolve()):
        raise HostedCallError("Live settings must be an ignored file beneath storage/")
    settings = load_settings(resolved)
    assert_p0_t04_live_allowed(settings)
    return settings


def _replay() -> int:
    settings = load_settings(ROOT / "config/settings.yaml", environ={})
    if not settings.fixtures_only:
        raise ConfigurationError("Offline replay requires tracked fixtures_only: true")
    results = run_primary_roles(load_contracts(), FixtureSender(FIXTURES), reason="offline replay")
    _print_summary(results)
    passed = all(result.outcome == "passed" for result in results)
    if passed:
        print(REPLAY_SUCCESS)
    return 0 if passed else 1


def _live(settings_path: Path) -> int:
    settings = _load_live_settings(settings_path)
    offline_log, replay_log = _read_successful_logs()
    catalog = load_contracts()
    secrets = _secrets(settings)

    def persist(result) -> None:
        write_role_result(result, LIVE_OUTPUT, secrets=secrets)

    with HttpxSender(settings) as sender:
        results = run_primary_roles(
            catalog,
            sender,
            secrets=secrets,
            reason=LIVE_REASON,
            on_result=persist,
        )
    artifacts = {result.contract.role: LIVE_OUTPUT / f"{result.contract.role}.json" for result in results}
    write_live_report(
        results,
        artifacts,
        LIVE_REPORT,
        commands={"offline": OFFLINE_COMMAND, "replay": REPLAY_COMMAND, "live": LIVE_COMMAND},
        runtime=_runtime(),
        offline_log=offline_log,
        replay_log=replay_log,
        secrets=secrets,
    )
    _print_summary(results)
    print(f"Report: {LIVE_REPORT}")
    return 0 if all(result.outcome == "passed" for result in results) else 2


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        return _live(args.settings) if args.live else _replay()
    except (ConfigurationError, ContractError, HostedCallError, OSError, ValueError) as exc:
        key = os.environ.get("NVIDIA_API_KEY")
        message = redact(str(exc), secrets=(key,) if key else ())
        print(f"ERROR: {message}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
