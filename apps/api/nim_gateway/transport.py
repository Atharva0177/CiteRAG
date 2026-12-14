"""Separate live HTTPX and fixture-only senders with secret-safe response metadata."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any, Protocol

import httpx
import yaml

from apps.api.config import Settings
from apps.api.hosted_calls import HostedCallError, assert_hosted_call_allowed
from apps.api.nim_gateway.contracts import EXPECTED_MODELS, EXPECTED_ROUTES, ROLE_NAMES
from apps.api.nim_gateway.roles import RequestSpec
from apps.api.observability import redact

LIVE_REASON = "P0-T04 provider availability and contract validation"
MAX_ERROR_CHARACTERS = 16 * 1024
ALLOWED_RESPONSE_HEADERS = {
    "content-type",
    "retry-after",
    "x-nvidia-request-id",
    "x-nvidia-status",
    "x-request-id",
    "x-ratelimit-limit",
    "x-ratelimit-remaining",
    "x-ratelimit-reset",
}


class TransportFailure(RuntimeError):
    def __init__(
        self,
        kind: str,
        message: str,
        *,
        status_code: int | None = None,
        headers: dict[str, str] | None = None,
        body: Any = None,
    ) -> None:
        super().__init__(message)
        self.kind = kind
        self.status_code = status_code
        self.headers = headers or {}
        self.body = body


class TransportResponse:
    def __init__(self, status_code: int, headers: dict[str, str], body: Any) -> None:
        self.status_code = status_code
        self.headers = headers
        self.body = body


class Sender(Protocol):
    def send(self, request: RequestSpec) -> TransportResponse:
        """Send one already-built role request or return its matching fixture."""


def assert_live_reason(settings: Settings, *, expected_reason: str = LIVE_REASON) -> None:
    assert_hosted_call_allowed(settings)
    if settings.live_call_reason != expected_reason:
        raise HostedCallError(f"CITERAG_LIVE_CALL_REASON must equal {expected_reason!r}")


def assert_p0_t04_live_allowed(settings: Settings) -> None:
    assert_live_reason(settings)


def _json_bytes(value: dict[str, Any]) -> bytes:
    try:
        return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise TransportFailure("serialization_error", "Request is not finite, serializable JSON") from exc


def _headers(response: httpx.Response) -> dict[str, str]:
    return {key: value for key, value in response.headers.items() if key.lower() in ALLOWED_RESPONSE_HEADERS}


def _reject_constant(value: str) -> None:
    raise ValueError(f"Non-finite JSON constant: {value}")


class HttpxSender:
    def __init__(
        self,
        settings: Settings,
        *,
        expected_reason: str = LIVE_REASON,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._settings = settings
        self._expected_reason = expected_reason
        self._secrets = (settings.nim_api_key,) if settings.nim_api_key else ()
        self._timeout = httpx.Timeout(180.0, connect=10.0, write=30.0, pool=10.0)
        self._client = httpx.Client(
            follow_redirects=False,
            trust_env=False,
            timeout=self._timeout,
            transport=transport,
        )

    def send(self, request: RequestSpec) -> TransportResponse:
        assert_live_reason(self._settings, expected_reason=self._expected_reason)
        if (
            request.role not in ROLE_NAMES
            or request.model != EXPECTED_MODELS[request.role]
            or request.method != "POST"
            or request.url != EXPECTED_ROUTES[request.role]
            or request.body.get("model") != request.model
        ):
            raise TransportFailure("contract_mismatch", "Request differs from the approved role/model/route contract")
        content = _json_bytes(request.body)
        try:
            response = self._client.request(
                request.method,
                request.url,
                content=content,
                headers={
                    "Authorization": f"Bearer {self._settings.nim_api_key}",
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                },
                timeout=self._timeout,
            )
        except httpx.TimeoutException as exc:
            raise TransportFailure("timeout", "Hosted request timed out") from exc
        except httpx.HTTPError as exc:
            raise TransportFailure("transport_error", "Hosted HTTP transport failed") from exc

        headers = _headers(response)
        if not 200 <= response.status_code < 300:
            body = redact(response.text[:MAX_ERROR_CHARACTERS], secrets=self._secrets)
            return TransportResponse(response.status_code, headers, body)
        try:
            body = response.json(parse_constant=_reject_constant)
        except (json.JSONDecodeError, ValueError) as exc:
            sanitized = redact(response.text[:MAX_ERROR_CHARACTERS], secrets=self._secrets)
            raise TransportFailure(
                "invalid_json",
                "Hosted success response was not strict JSON",
                status_code=response.status_code,
                headers=headers,
                body=sanitized,
            ) from exc
        return TransportResponse(response.status_code, headers, redact(body, secrets=self._secrets))

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> HttpxSender:
        return self

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> None:
        self._client.close()


class FixtureSender:
    def __init__(self, fixture_dir: Path) -> None:
        manifest = yaml.safe_load((fixture_dir / "manifest.yaml").read_text(encoding="utf-8"))
        if not isinstance(manifest, dict) or manifest.get("schema_version") != 1:
            raise ValueError("Fixture manifest requires schema_version: 1")
        files = manifest.get("fixtures")
        if not isinstance(files, dict) or set(files) != set(ROLE_NAMES):
            raise ValueError("Fixture manifest must contain exactly the five roles")
        self._fixtures = {}
        for role, filename in files.items():
            if not isinstance(filename, str) or Path(filename).name != filename:
                raise ValueError("Fixture filenames must be local files")
            value = json.loads((fixture_dir / filename).read_text(encoding="utf-8"), parse_constant=_reject_constant)
            if value.get("role") != role or value.get("schema_version") != 1:
                raise ValueError(f"Fixture role/schema mismatch for {role}")
            self._fixtures[role] = value

    def send(self, request: RequestSpec) -> TransportResponse:
        fixture = self._fixtures[request.role]
        expected = fixture["request"]
        actual = {"model": request.model, "method": request.method, "url": request.url, "body": request.body}
        if actual != expected:
            raise TransportFailure("fixture_mismatch", f"Request does not match committed {request.role} fixture")
        response = fixture["response"]
        return TransportResponse(
            status_code=response["status_code"],
            headers={key: value for key, value in response["headers"].items() if key in ALLOWED_RESPONSE_HEADERS},
            body=copy.deepcopy(response["body"]),
        )
