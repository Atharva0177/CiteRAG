"""Single P0 gateway boundary for metadata, redaction, failures, and serial role execution."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal

from apps.api.hosted_calls import HostedCallError
from apps.api.nim_gateway.contracts import ROLE_NAMES, ContractCatalog, ModelContract, Role
from apps.api.nim_gateway.roles import (
    RequestSpec,
    ResponseValidationError,
    extract_response_metadata,
    validate_response,
)
from apps.api.nim_gateway.smoke_inputs import build_smoke_requests
from apps.api.nim_gateway.transport import ALLOWED_RESPONSE_HEADERS, Sender, TransportFailure
from apps.api.observability import redact

Outcome = Literal["passed", "failed", "not_attempted"]
STOP_STATUSES = {401, 403, 429}


def _safe_headers(headers: dict[str, str]) -> dict[str, str]:
    return {key: value for key, value in headers.items() if key.lower() in ALLOWED_RESPONSE_HEADERS}


def _model_validation(observed_model: str | None, requested_model: str) -> dict[str, Any]:
    warnings = []
    model_match = None
    if observed_model is None:
        warnings.append("response model not supplied")
    else:
        model_match = observed_model == requested_model
        if not model_match:
            warnings.append("response model differs from requested model")
    return {"observed_model": observed_model, "model_match": model_match, "warnings": warnings}


def _failed_validation(request: RequestSpec, body: Any) -> dict[str, Any]:
    try:
        metadata = extract_response_metadata(request.role, body)
    except ResponseValidationError:
        return {"status": "failed", "observed_model": None, "model_match": None, "warnings": []}
    return {
        "status": "failed",
        **_model_validation(metadata["observed_model"], request.model),
        "usage": metadata["usage"],
        "finish_reason": metadata["finish_reason"],
        "reasoning": metadata["reasoning"],
    }


def no_fallback() -> dict[str, Any]:
    return {"triggered": False, "fallback_model": None, "reason": None, "executed": False}


@dataclass(frozen=True)
class RoleResult:
    contract: ModelContract
    outcome: Outcome
    procedure_reason: str
    request: RequestSpec | None = None
    started_at: str | None = None
    latency_ms: float | None = None
    status_code: int | None = None
    response_headers: dict[str, str] = field(default_factory=dict)
    response_body: Any = None
    validation: dict[str, Any] = field(default_factory=dict)
    error: dict[str, Any] | None = None
    fallback: dict[str, Any] = field(default_factory=no_fallback)
    stop_after: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": 1,
            "task": "P0-T04",
            "reason": self.procedure_reason,
            "role": self.contract.role,
            "outcome": self.outcome,
            "started_at": self.started_at,
            "latency_ms": self.latency_ms,
            "request": None
            if self.request is None
            else {
                "method": self.request.method,
                "url": self.request.url,
                "body": self.request.body,
            },
            "requested_model": self.contract.model,
            "documented_version": self.contract.documented_version,
            "sources": asdict(self.contract.source),
            "status_code": self.status_code,
            "response_headers": self.response_headers,
            "response_body": self.response_body,
            "observed_model": self.validation.get("observed_model"),
            "usage": self.validation.get("usage"),
            "finish_reason": self.validation.get("finish_reason"),
            "reasoning": self.validation.get("reasoning", {}),
            "validation": self.validation,
            "error": self.error,
            "fallback": self.fallback,
        }


class NimGateway:
    def __init__(
        self,
        catalog: ContractCatalog,
        sender: Sender,
        *,
        secrets: tuple[str, ...] = (),
        procedure_reason: str = "offline replay",
        clock: Callable[[], datetime] | None = None,
        monotonic_clock: Callable[[], float] = time.perf_counter,
    ) -> None:
        self.catalog = catalog
        self.sender = sender
        self.secrets = secrets
        self.procedure_reason = procedure_reason
        self.clock = clock or (lambda: datetime.now(UTC))
        self.monotonic_clock = monotonic_clock
        self.requests = build_smoke_requests(catalog)

    def execute(self, role: Role) -> RoleResult:
        contract = self.catalog.for_role(role)
        request = self.requests[role]
        started_at = self.clock().isoformat(timespec="milliseconds").replace("+00:00", "Z")
        started = self.monotonic_clock()
        try:
            response = self.sender.send(request)
        except HostedCallError as exc:
            return self._failure(
                contract, request, started_at, started, "authorization", str(exc), stop_after=True
            )
        except TransportFailure as exc:
            return self._failure(
                contract,
                request,
                started_at,
                started,
                exc.kind,
                str(exc),
                status_code=exc.status_code,
                headers=exc.headers,
                body=exc.body,
            )

        if not 200 <= response.status_code < 300:
            return self._failure(
                contract,
                request,
                started_at,
                started,
                "http_error",
                f"Hosted endpoint returned HTTP {response.status_code}",
                status_code=response.status_code,
                headers=response.headers,
                body=response.body,
            )
        try:
            validated = validate_response(role, response.body)
        except ResponseValidationError as exc:
            return self._failure(
                contract,
                request,
                started_at,
                started,
                "schema_mismatch",
                str(exc),
                status_code=response.status_code,
                headers=response.headers,
                body=response.body,
                validation=_failed_validation(request, response.body),
            )

        validation = {
            "status": "passed",
            **_model_validation(validated.observed_model, request.model),
            "usage": validated.usage,
            "finish_reason": validated.finish_reason,
            "reasoning": validated.reasoning,
            "data": validated.data,
        }
        return RoleResult(
            contract=contract,
            outcome="passed",
            procedure_reason=self.procedure_reason,
            request=request,
            started_at=started_at,
            latency_ms=self._latency(started),
            status_code=response.status_code,
            response_headers=_safe_headers(response.headers),
            response_body=redact(response.body, secrets=self.secrets),
            validation=redact(validation, secrets=self.secrets),
        )

    def _latency(self, started: float) -> float:
        return round(max(0.0, self.monotonic_clock() - started) * 1000, 3)

    def _failure(
        self,
        contract: ModelContract,
        request: RequestSpec,
        started_at: str,
        started: float,
        kind: str,
        message: str,
        *,
        status_code: int | None = None,
        headers: dict[str, str] | None = None,
        body: Any = None,
        validation: dict[str, Any] | None = None,
        stop_after: bool = False,
    ) -> RoleResult:
        fallback = no_fallback()
        if contract.role == "answer" and status_code in {404, 410}:
            fallback = {
                "triggered": True,
                "fallback_model": "llama-3.3-nemotron-super-49b-v1.5",
                "reason": "Super VL returned 404/410; review documented change or withdrawal fallback",
                "executed": False,
            }
        if contract.role == "verify" and (kind == "timeout" or status_code == 429):
            fallback = {
                "triggered": True,
                "fallback_model": "qwen/qwen4-35b-a3b",
                "reason": (
                    "Nemotron-3.5-Lightning-30B-A3B timed out or was rate limited; "
                    "review qwen/qwen4-35b-a3b with a lower claim batch size"
                ),
                "executed": False,
            }
        return RoleResult(
            contract=contract,
            outcome="failed",
            procedure_reason=self.procedure_reason,
            request=request,
            started_at=started_at,
            latency_ms=self._latency(started),
            status_code=status_code,
            response_headers=_safe_headers(headers or {}),
            response_body=redact(body, secrets=self.secrets),
            validation=redact(
                validation
                if validation is not None
                else {"status": "failed", "observed_model": None, "model_match": None, "warnings": []},
                secrets=self.secrets,
            ),
            error=redact({"kind": kind, "message": message}, secrets=self.secrets),
            fallback=fallback,
            stop_after=stop_after or status_code in STOP_STATUSES,
        )


def not_attempted(contract: ModelContract, procedure_reason: str, stop_reason: str) -> RoleResult:
    return RoleResult(
        contract=contract,
        outcome="not_attempted",
        procedure_reason=procedure_reason,
        error={"kind": "not_attempted", "message": stop_reason},
        validation={"status": "not_attempted", "observed_model": None, "model_match": None, "warnings": []},
    )


def run_primary_roles(
    catalog: ContractCatalog,
    sender: Sender,
    *,
    secrets: tuple[str, ...] = (),
    reason: str = "offline replay",
    on_result: Callable[[RoleResult], None] | None = None,
    clock: Callable[[], datetime] | None = None,
    monotonic_clock: Callable[[], float] = time.perf_counter,
) -> list[RoleResult]:
    gateway = NimGateway(
        catalog,
        sender,
        secrets=secrets,
        procedure_reason=reason,
        clock=clock,
        monotonic_clock=monotonic_clock,
    )
    results = []
    stop_reason = None
    for role in ROLE_NAMES:
        if stop_reason is None:
            result = gateway.execute(role)
            if result.stop_after:
                stop_reason = f"Stopped after {role}: {result.error['message']}"
        else:
            result = not_attempted(catalog.for_role(role), reason, stop_reason)
        results.append(result)
        if on_result is not None:
            on_result(result)
    return results
