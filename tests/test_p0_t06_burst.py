"""P0-T06 offline tests: burst replay report, live gating, CLI defaults."""

from __future__ import annotations

from pathlib import Path

import pytest

from packages.eval import p0_burst

FIXTURES = Path("tests/fixtures/nim/errors")


def test_offline_replay_covers_all_scenarios_without_network() -> None:
    report = p0_burst.run_offline_replay(FIXTURES)
    scenarios = report["scenarios"]
    assert set(scenarios) == {
        "rate_limited_then_ok",
        "server_error_twice_then_ok",
        "timeout_then_ok",
        "persistent_rate_limit",
        "non_retryable_auth",
    }
    assert scenarios["rate_limited_then_ok"]["status_code"] == 200
    assert scenarios["server_error_twice_then_ok"]["attempts"] == 3
    assert scenarios["persistent_rate_limit"]["gave_up"] is True
    assert scenarios["non_retryable_auth"]["attempts"] == 1


def test_live_burst_requires_explicit_authorization(tmp_path) -> None:
    from apps.api.config import Settings
    from apps.api.hosted_calls import HostedCallError

    settings = Settings(
        environment="development", fixtures_only=True, development_user_id="d", log_level="INFO"
    )
    with pytest.raises(HostedCallError):
        p0_burst.run_live_burst(settings, tmp_path)


def test_live_burst_requires_matching_reason(tmp_path) -> None:
    from apps.api.config import Settings

    settings = Settings(
        environment="development",
        fixtures_only=False,
        development_user_id="d",
        log_level="INFO",
        allow_live_nim=True,
        nim_api_key="key",
        live_call_reason="wrong reason",
    )
    with pytest.raises(PermissionError, match="P0-T06"):
        p0_burst.run_live_burst(settings, tmp_path)


def test_live_burst_rejects_out_of_range_calls(tmp_path) -> None:
    from apps.api.config import Settings

    settings = Settings(
        environment="development",
        fixtures_only=False,
        development_user_id="d",
        log_level="INFO",
        allow_live_nim=True,
        nim_api_key="key",
        live_call_reason=p0_burst.LIVE_REASON,
    )
    with pytest.raises(ValueError, match="calls"):
        p0_burst.run_live_burst(settings, tmp_path, calls=p0_burst.BURST_CALLS + 1)


def test_cli_defaults_are_offline() -> None:
    args = p0_burst._parser().parse_args([])
    assert args.live is False
    assert args.calls == p0_burst.BURST_CALLS
    assert args.proof == p0_burst.DEFAULT_PROOF


def test_cli_main_offline_runs(capsys) -> None:
    assert p0_burst.main(["--fixtures", str(FIXTURES)]) == 0
    import json

    out = json.loads(capsys.readouterr().out)
    assert "scenarios" in out
