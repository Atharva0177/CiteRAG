"""P5-T05 wiring: default_chat_services must forward the hosted expected-reason.

Regression: the P5-T05 verifier-off driver configures
``CITERAG_LIVE_CALL_REASON='P5-T05 ablations on the frozen final_v1 gold set'``,
but ``default_chat_services`` built ``HttpxSender(settings)`` with the frozen
P0-T04 default, so ``assert_live_reason`` rejected every hosted send before
the network was touched (62 answer-stage failures plus 16 rewrite-triggered
items with no persisted assistant row in the first live attempts).
"""

from __future__ import annotations

import pytest

from apps.api.config import Settings
from apps.api.nim_gateway import transport
from apps.api.services.chat_orchestrator import default_chat_services

P5_REASON = "P5-T05 ablations on the frozen final_v1 gold set"


class _CapturingSender:
    """Stands in for HttpxSender; records the expected_reason it was built with."""

    instances: list[_CapturingSender]

    def __init__(self, settings, *, expected_reason=None, transport=None):  # noqa: ARG002
        type(self).instances.append(self)
        self.expected_reason = expected_reason


@pytest.fixture()
def captured_sender(monkeypatch):
    _CapturingSender.instances = []
    monkeypatch.setattr(transport, "HttpxSender", _CapturingSender)
    monkeypatch.setenv("DATABASE_URL", "postgresql://unused@127.0.0.1/unused")
    return _CapturingSender.instances


def _settings() -> Settings:
    return Settings(
        environment="development",
        fixtures_only=False,
        development_user_id="p5-t05-live",
        log_level="INFO",
        nim_api_key="not-a-real-key",
        allow_live_nim=True,
        live_call_reason=P5_REASON,
    )


def test_default_expected_reason_is_the_p0_t04_contract(captured_sender):
    default_chat_services(_settings())
    assert captured_sender, "HttpxSender was never constructed"
    assert captured_sender[0].expected_reason == transport.LIVE_REASON


def test_hosted_expected_reason_override_reaches_the_sender(captured_sender):
    default_chat_services(_settings(), hosted_expected_reason=P5_REASON)
    assert captured_sender, "HttpxSender was never constructed"
    assert captured_sender[0].expected_reason == P5_REASON