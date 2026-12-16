import argparse
import copy
import hashlib
import json
import os
import platform
import re
import subprocess
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path
from typing import Any, Literal

from apps.api.config import ConfigurationError, Settings, load_settings
from apps.api.hosted_calls import HostedCallError
from apps.api.nim_gateway.capabilities import (
    HOSTED_INPUT_CHAR_LIMIT,
    HOSTED_INPUT_LIMIT,
    LIVE_REASON,
    MAX_HOSTED_CALLS,
    MIN_LIVE_START_INTERVAL_SECONDS,
    NATIVE_EMBED_DIMENSION,
    PROBE_IDS,
    EmbeddingMeasurement,
    EmbedTokenizer,
    FixtureEmbedTokenizer,
    build_boundary_text,
    build_embed_batch_request,
    build_rerank_candidates_request,
    calibrate_hosted_delta,
    load_pinned_embed_tokenizer,
    measure_embed_response,
    measure_rerank_response,
    measurement_validation_data,
    select_char_efficient_unit,
)
from apps.api.nim_gateway.capability_evidence import (
    write_jsonl,
    write_model_limits_report,
    write_multilingual_report,
    write_probe_result,
    write_tokenizer_metadata,
)
from apps.api.nim_gateway.contracts import (
    EXPECTED_MODELS,
    EXPECTED_ROUTES,
    ContractError,
    load_contracts,
)
from apps.api.nim_gateway.roles import RequestSpec, ResponseValidationError, ValidatedResponse
from apps.api.nim_gateway.transport import (
    ALLOWED_RESPONSE_HEADERS,
    HttpxSender,
    Sender,
    TransportFailure,
    TransportResponse,
    assert_live_reason,
)
from apps.api.observability import redact
from packages.eval.p0_multilingual import (
    Passage,
    Query,
    build_query_outcome,
    load_corpus,
    load_queries,
    rank_passages,
    select_dense_candidates,
    summarize_all_languages,
    validate_dataset,
)

MANIFEST_KEYS = {
    "schema_version", "synthetic", "counts", "probe_ids", "fixtures",
    "corpus_sha256", "queries_sha256", "tokenizer",
}
FIXTURE_TOKENIZER = {"kind": "fixture_whitespace", "template_overhead": 2, "hosted_delta": 1, "repeat_unit": "token"}


class FixtureMismatch(ValueError):
    pass


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def _reject_constant(value):
    raise ValueError(f"Non-finite JSON constant: {value}")


def _read_json(path):
    raw = Path(path).read_bytes()
    if b"\r" in raw or not raw.endswith(b"\n"):
        raise ValueError(f"Fixture must use UTF-8 LF bytes with final LF: {path.name}")
    return json.loads(raw, object_pairs_hook=_unique_object, parse_constant=_reject_constant), raw


def _request_key(model, method, url, body):
    value = {"model": model, "method": method, "url": url, "body": body}
    return json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":"))


def _check_request(request):
    if (
        request.role not in {"embed", "rerank"}
        or request.model != EXPECTED_MODELS[request.role]
        or request.method != "POST"
        or request.url != EXPECTED_ROUTES[request.role]
        or not isinstance(request.body, dict)
        or request.body.get("model") != request.model
    ):
        raise FixtureMismatch("Request differs from the synthetic role/model/route contract")
    return _request_key(request.model, request.method, request.url, request.body)


class ProbeFixtureSender:
    def __init__(self, fixture_dir: Path) -> None:
        self._root = Path(fixture_dir)
        manifest, _ = _read_json(self._root / "manifest.json")
        if set(manifest) != MANIFEST_KEYS or manifest["schema_version"] != 1 or manifest["synthetic"] is not True:
            raise ValueError("Fixture manifest schema differs from P0-T05 contract")
        if manifest["counts"] != {"calls": 31, "passages": 18, "queries": 12}:
            raise ValueError("Fixture manifest counts differ from 31/18/12")
        if tuple(manifest["probe_ids"]) != PROBE_IDS or tuple(manifest["fixtures"]) != PROBE_IDS:
            raise ValueError("Fixture manifest probe IDs or order differ from stable budget")
        if manifest["tokenizer"] != FIXTURE_TOKENIZER:
            raise ValueError("Fixture tokenizer metadata differs from whitespace/delta contract")
        for name, key in (("corpus.jsonl", "corpus_sha256"), ("queries.jsonl", "queries_sha256")):
            digest = hashlib.sha256((self._root / name).read_bytes()).hexdigest()
            if manifest[key] != digest:
                raise ValueError(f"Frozen input sha256 mismatch: {name}")

        self._fixtures = {}
        for slot, probe_id in enumerate(PROBE_IDS, 1):
            entry = manifest["fixtures"][probe_id]
            if set(entry) != {"file", "sha256"} or entry["file"] != f"responses/{probe_id}.json":
                raise ValueError(f"Fixture manifest path mismatch: {probe_id}")
            if not isinstance(entry["sha256"], str) or not re.fullmatch(r"[0-9a-f]{64}", entry["sha256"]):
                raise ValueError(f"Fixture sha256 must be lowercase hex: {probe_id}")
            fixture, raw = _read_json(self._root / entry["file"])
            if hashlib.sha256(raw).hexdigest() != entry["sha256"]:
                raise ValueError(f"Fixture response sha256 mismatch: {probe_id}")
            expected_keys = {"schema_version", "synthetic", "probe_id", "budget_slot", "request", "response"}
            if set(fixture) != expected_keys or fixture["schema_version"] != 1 or fixture["synthetic"] is not True:
                raise ValueError(f"Fixture schema mismatch: {probe_id}")
            if fixture["probe_id"] != probe_id or fixture["budget_slot"] != slot:
                raise ValueError(f"Fixture identity/budget mismatch: {probe_id}")
            raw_request = fixture["request"]
            if set(raw_request) != {"model", "method", "url", "body"}:
                raise ValueError(f"Fixture request schema mismatch: {probe_id}")
            role = "embed" if raw_request["model"] == EXPECTED_MODELS["embed"] else "rerank"
            request = RequestSpec(role=role, **raw_request)
            try:
                key = _check_request(request)
            except FixtureMismatch as exc:
                raise ValueError(f"Fixture request contract mismatch: {probe_id}") from exc
            if key in self._fixtures:
                raise ValueError(f"Duplicate canonical fixture request: {probe_id}")
            response = fixture["response"]
            if set(response) != {"status_code", "headers", "body"}:
                raise ValueError(f"Fixture response schema mismatch: {probe_id}")
            status = response["status_code"]
            headers = response["headers"]
            if type(status) is not int or not 100 <= status <= 599:
                raise ValueError(f"Fixture response status mismatch: {probe_id}")
            if not isinstance(headers, dict) or any(
                not isinstance(key, str) or key.lower() not in ALLOWED_RESPONSE_HEADERS or not isinstance(value, str)
                for key, value in headers.items()
            ):
                raise ValueError(f"Fixture response headers are not allowlisted strings: {probe_id}")
            self._fixtures[key] = TransportResponse(status, dict(headers), response["body"])

    def send(self, request: RequestSpec) -> TransportResponse:
        key = _check_request(request)
        if key not in self._fixtures:
            raise FixtureMismatch("No synthetic fixture exactly matches request model/method/route/body")
        response = self._fixtures[key]
        return TransportResponse(response.status_code, dict(response.headers), copy.deepcopy(response.body))


ProbeOutcome = Literal["passed", "anticipated_rejection", "failed"]


@dataclass(frozen=True)
class ProbeResult:
    probe_id: str
    budget_slot: int
    sequence: int
    request: RequestSpec
    started_at: str
    latency_ms: float
    status_code: int | None
    response_headers: dict[str, str]
    response_body: Any
    outcome: ProbeOutcome
    validation: dict[str, Any]
    error: dict[str, Any] | None
    stop_after: bool
    measurement: EmbeddingMeasurement | ValidatedResponse | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": 1,
            "task": "P0-T05",
            "reason": LIVE_REASON,
            "probe_id": self.probe_id,
            "budget_slot": self.budget_slot,
            "sequence": self.sequence,
            "outcome": self.outcome,
            "started_at": self.started_at,
            "latency_ms": self.latency_ms,
            "request": {
                "model": self.request.model,
                "method": self.request.method,
                "url": self.request.url,
                "body": copy.deepcopy(self.request.body),
            },
            "status_code": self.status_code,
            "response_headers": copy.deepcopy(self.response_headers),
            "response_body": copy.deepcopy(self.response_body),
            "validation": copy.deepcopy(self.validation),
            "error": copy.deepcopy(self.error),
            "stop_after": self.stop_after,
            "retry_count": 0,
            "fallback_executed": False,
        }


@dataclass(frozen=True)
class ContractState:
    hosted_delta: int
    largest_successful_batch: int
    batch_four_passed: bool
    rerank_30_passed: bool


@dataclass(frozen=True)
class QualityState:
    passage_vectors: dict[str, tuple[float, ...]]
    outcomes: list[dict[str, Any]]
    language_summaries: dict[str, dict[str, Any]]


@dataclass(frozen=True)
class ProcedureOutcome:
    results: list[ProbeResult]
    contract: ContractState | None
    quality: QualityState | None
    complete: bool
    error: str | None


class ProcedureStopped(RuntimeError):
    def __init__(self, result: ProbeResult, message: str | None = None) -> None:
        self.result = result
        super().__init__(message or f"{result.probe_id}: {result.outcome}")


class ProbeExecutor:
    def __init__(
        self,
        sender: Sender,
        *,
        live: bool,
        secrets: tuple[str, ...] = (),
        on_result: Callable[[ProbeResult], None] | None = None,
        monotonic_clock: Callable[[], float] = time.perf_counter,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._sender = sender
        self._live = live
        self._secrets = secrets
        self._on_result = on_result
        self._monotonic = monotonic_clock
        self._sleep = sleep
        self._clock = clock or (lambda: datetime.now(UTC))
        self._results: list[ProbeResult] = []
        self._used_slots: set[int] = set()
        self._last_send_started: float | None = None
        self._stopped = False

    @property
    def results(self) -> tuple[ProbeResult, ...]:
        return tuple(self._results)

    def stop(self) -> None:
        """Deny all later transport after a dependent-contract or orchestration failure."""
        self._stopped = True

    def _validate_call(
        self,
        probe_id: str,
        budget_slot: int,
        request: RequestSpec,
        kind: str,
        expected_count: int,
        expected_dimension: int | None,
        anticipated_statuses: frozenset[int],
    ) -> None:
        if len(self._results) >= MAX_HOSTED_CALLS:
            raise ValueError("P0-T05 hosted-call budget is exhausted")
        if self._stopped:
            raise RuntimeError("Procedure is stopped; no later transport is allowed")
        if type(budget_slot) is not int or not 1 <= budget_slot <= MAX_HOSTED_CALLS:
            raise ValueError("Probe budget slot must be between 1 and 31")
        if probe_id != PROBE_IDS[budget_slot - 1]:
            raise ValueError("Probe ID does not match stable probe ID for its budget slot")
        if budget_slot in self._used_slots or (
            self._used_slots and budget_slot <= max(self._used_slots)
        ):
            raise ValueError("Probe budget slots must be unique and strictly increasing")
        if kind not in {"embed", "rerank"} or request.role != kind:
            raise ValueError("Probe kind must match request role")
        if type(expected_count) is not int or expected_count < 1:
            raise ValueError("expected_count must be positive")
        if not anticipated_statuses <= {400, 413, 422}:
            raise ValueError("Only HTTP 400/413/422 may be anticipated")
        if anticipated_statuses and budget_slot not in {4, 5, 6, 8, 11}:
            raise ValueError("Anticipated statuses require an allowed anticipated probe context")
        if expected_dimension is not None and (
            type(expected_dimension) is not int or expected_dimension < 1
        ):
            raise ValueError("expected_dimension must be positive or None")
        if self._live and kind == "embed" and expected_dimension != NATIVE_EMBED_DIMENSION:
            raise ValueError("Every live embed call must require 4096 dimensions")
        if kind == "rerank" and expected_dimension is not None:
            raise ValueError("Rerank calls do not accept expected_dimension")

    def _start_send(self) -> float:
        if self._live and self._last_send_started is not None:
            elapsed = self._monotonic() - self._last_send_started
            remaining = MIN_LIVE_START_INTERVAL_SECONDS - elapsed
            if remaining > 0:
                self._sleep(remaining)
        started = self._monotonic()
        if self._live:
            self._last_send_started = started
        return started

    def _timestamp(self) -> str:
        value = self._clock()
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Probe clock must return an aware datetime")
        return value.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")

    def _append(self, result: ProbeResult) -> ProbeResult:
        self._results.append(result)
        self._used_slots.add(result.budget_slot)
        if result.stop_after:
            self._stopped = True
        if self._on_result is not None:
            self._on_result(result)
        return result

    def call(
        self,
        probe_id: str,
        budget_slot: int,
        request: RequestSpec,
        *,
        kind: Literal["embed", "rerank"],
        expected_count: int,
        expected_dimension: int | None = None,
        anticipated_statuses: frozenset[int] = frozenset(),
        stop_on_success: bool = False,
    ) -> ProbeResult:
        self._validate_call(
            probe_id,
            budget_slot,
            request,
            kind,
            expected_count,
            expected_dimension,
            anticipated_statuses,
        )
        sequence = len(self._results) + 1
        started = self._start_send()
        started_at = self._timestamp()

        def finish(
            *,
            status_code: int | None,
            headers: Mapping[str, str],
            body: Any,
            outcome: ProbeOutcome,
            validation: dict[str, Any] | None = None,
            error: dict[str, Any] | None = None,
            stop_after: bool,
            measurement: EmbeddingMeasurement | ValidatedResponse | None = None,
        ) -> ProbeResult:
            safe_headers = {
                str(key).lower(): str(value)
                for key, value in headers.items()
                if str(key).lower() in ALLOWED_RESPONSE_HEADERS
            }
            latency = max(0.0, (self._monotonic() - started) * 1000.0)
            result = ProbeResult(
                probe_id=probe_id,
                budget_slot=budget_slot,
                sequence=sequence,
                request=request,
                started_at=started_at,
                latency_ms=latency,
                status_code=status_code,
                response_headers=redact(safe_headers, secrets=self._secrets),
                response_body=redact(body, secrets=self._secrets),
                outcome=outcome,
                validation=redact(validation or {}, secrets=self._secrets),
                error=redact(error, secrets=self._secrets),
                stop_after=stop_after,
                measurement=measurement,
            )
            return self._append(result)

        try:
            response = self._sender.send(request)
        except TransportFailure as exc:
            return finish(
                status_code=exc.status_code,
                headers=exc.headers,
                body=exc.body,
                outcome="failed",
                error={"kind": exc.kind, "message": str(exc)},
                stop_after=True,
            )
        except FixtureMismatch as exc:
            return finish(
                status_code=None,
                headers={},
                body=None,
                outcome="failed",
                error={"kind": "fixture_mismatch", "message": str(exc)},
                stop_after=True,
            )

        if not 200 <= response.status_code < 300:
            anticipated = response.status_code in anticipated_statuses
            return finish(
                status_code=response.status_code,
                headers=response.headers,
                body=response.body,
                outcome="anticipated_rejection" if anticipated else "failed",
                error=None if anticipated else {
                    "kind": "http_status",
                    "message": f"Unexpected HTTP {response.status_code}",
                },
                stop_after=not anticipated,
            )

        try:
            if kind == "embed":
                measurement = measure_embed_response(
                    response.body,
                    expected_count=expected_count,
                    expected_dimension=expected_dimension,
                )
                if measurement.usage is None:
                    raise ResponseValidationError("embedding usage.total_tokens is required")
            else:
                measurement = measure_rerank_response(response.body, expected_count=expected_count)
            if measurement.observed_model is not None and measurement.observed_model != request.model:
                raise ResponseValidationError("observed response model differs from request model")
            validation = measurement_validation_data(measurement)
        except ResponseValidationError as exc:
            return finish(
                status_code=response.status_code,
                headers=response.headers,
                body=response.body,
                outcome="failed",
                error={"kind": "response_validation", "message": str(exc)},
                stop_after=True,
            )

        if stop_on_success:
            return finish(
                status_code=response.status_code,
                headers=response.headers,
                body=response.body,
                outcome="failed",
                validation=validation,
                error={
                    "kind": "contract_contradiction",
                    "message": "Successful 10,241-token NONE response contradicts the measured hypothesis",
                },
                stop_after=True,
                measurement=measurement,
            )
        return finish(
            status_code=response.status_code,
            headers=response.headers,
            body=response.body,
            outcome="passed",
            validation=validation,
            stop_after=False,
            measurement=measurement,
        )


CAPACITY_REJECTIONS = frozenset({400, 413, 422})


def _measurement(result: ProbeResult, expected_type: type) -> Any:
    if result.outcome != "passed":
        raise ProcedureStopped(result)
    if not isinstance(result.measurement, expected_type):
        raise ProcedureStopped(result, f"{result.probe_id}: missing {expected_type.__name__}")
    return result.measurement


def _calibrate(
    result: ProbeResult,
    tokenizer: EmbedTokenizer,
    texts: Sequence[str],
    input_type: Literal["query", "passage"],
    hosted_delta: int | None,
) -> int:
    measurement = _measurement(result, EmbeddingMeasurement)
    try:
        return calibrate_hosted_delta(
            tokenizer,
            texts,
            input_type=input_type,
            usage=measurement.usage or {},
            known_delta=hosted_delta,
        )
    except (ResponseValidationError, ValueError) as exc:
        raise ProcedureStopped(result, f"{result.probe_id}: {exc}") from exc


def _strict_usage_total(result: ProbeResult) -> int:
    measurement = _measurement(result, EmbeddingMeasurement)
    value = (measurement.usage or {}).get("total_tokens")
    if type(value) is not int or value < 0:
        raise ProcedureStopped(result, f"{result.probe_id}: invalid usage.total_tokens")
    return value


def _boundary_text(
    tokenizer: EmbedTokenizer,
    *,
    target_hosted_tokens: int,
    input_type: Literal["query", "passage"],
    hosted_delta: int,
) -> str:
    """Build exact-token boundary text, falling back to a char-efficient unit under the hosted char cap."""
    text = build_boundary_text(
        tokenizer,
        target_hosted_tokens=target_hosted_tokens,
        input_type=input_type,
        hosted_delta=hosted_delta,
    )
    if len(text) > HOSTED_INPUT_CHAR_LIMIT:
        unit = select_char_efficient_unit(tokenizer, input_type=input_type)
        text = build_boundary_text(
            tokenizer,
            target_hosted_tokens=target_hosted_tokens,
            input_type=input_type,
            hosted_delta=hosted_delta,
            unit=unit,
            max_chars=HOSTED_INPUT_CHAR_LIMIT,
        )
    return text


def run_contract_phase(
    executor: ProbeExecutor,
    tokenizer: EmbedTokenizer,
    *,
    expected_dimension: int | None,
) -> ContractState:
    contracts = load_contracts()
    embed_contract = contracts.for_role("embed")
    hosted_delta = None
    largest_successful_batch = 0
    batch_four_passed = False
    texts = [f"contract passage {index:02d} unique" for index in range(63)]
    offset = 0

    for slot, size in enumerate((1, 2, 4, 8, 16, 32), 1):
        batch = texts[offset : offset + size]
        offset += size
        request = build_embed_batch_request(
            embed_contract, batch, input_type="passage", truncate="NONE"
        )
        result = executor.call(
            f"embed-batch-{size:02d}",
            slot,
            request,
            kind="embed",
            expected_count=size,
            expected_dimension=expected_dimension,
            anticipated_statuses=CAPACITY_REJECTIONS if size > 4 else frozenset(),
        )
        if result.outcome == "anticipated_rejection":
            break
        _measurement(result, EmbeddingMeasurement)
        hosted_delta = _calibrate(result, tokenizer, batch, "passage", hosted_delta)
        largest_successful_batch = size
        if size == 4:
            batch_four_passed = True

    if hosted_delta is None or not batch_four_passed:
        result = executor.results[-1]
        raise ProcedureStopped(result, "Required embed batch four did not pass")

    boundaries = (
        (7, "embed-token-10240-none", 10240, "NONE"),
        (8, "embed-token-10241-none", 10241, "NONE"),
        (9, "embed-token-10241-end", 10241, "END"),
    )
    for slot, probe_id, target, truncate in boundaries:
        text = _boundary_text(
            tokenizer,
            target_hosted_tokens=target,
            input_type="passage",
            hosted_delta=hosted_delta,
        )
        request = build_embed_batch_request(
            embed_contract, [text], input_type="passage", truncate=truncate
        )
        result = executor.call(
            probe_id,
            slot,
            request,
            kind="embed",
            expected_count=1,
            expected_dimension=expected_dimension,
            anticipated_statuses=CAPACITY_REJECTIONS if slot == 8 else frozenset(),
            stop_on_success=slot == 8,
        )
        if slot == 8 and result.outcome == "anticipated_rejection":
            continue
        _measurement(result, EmbeddingMeasurement)
        if slot == 9:
            predicted = tokenizer.templated_count(text, input_type="passage") + hosted_delta
            used = _strict_usage_total(result)
            if predicted != HOSTED_INPUT_LIMIT + 1 or used != HOSTED_INPUT_LIMIT:
                raise ProcedureStopped(
                    result,
                    f"END truncation usage mismatch: predicted={predicted}, hosted={used}",
                )
        else:
            _calibrate(result, tokenizer, [text], "passage", hosted_delta)

    rerank_30_passed = run_rerank_capacity_phase(executor)

    return ContractState(
        hosted_delta=hosted_delta,
        largest_successful_batch=largest_successful_batch,
        batch_four_passed=batch_four_passed,
        rerank_30_passed=rerank_30_passed,
    )


def run_rerank_capacity_phase(executor: ProbeExecutor) -> bool:
    """Slots 10–11: 30-candidate rerank must pass; 31 may pass or be an anticipated rejection."""
    rerank_contract = load_contracts().for_role("rerank")
    request = build_rerank_candidates_request(
        rerank_contract,
        "contract capacity query",
        [f"capacity candidate {index:02d} unique text" for index in range(30)],
        truncate="NONE",
    )
    result = executor.call(
        "rerank-capacity-30", 10, request, kind="rerank", expected_count=30
    )
    measurement = _measurement(result, ValidatedResponse)
    top_eight = measurement.data["rankings"][:8]
    if len(top_eight) != 8 or len({item["index"] for item in top_eight}) != 8:
        raise ProcedureStopped(result, "Cannot select eight unique candidates from valid 30-candidate response")

    request = build_rerank_candidates_request(
        rerank_contract,
        "contract capacity query",
        [f"capacity candidate {index:02d} unique text" for index in range(31)],
        truncate="NONE",
    )
    result = executor.call(
        "rerank-capacity-31",
        11,
        request,
        kind="rerank",
        expected_count=31,
        anticipated_statuses=CAPACITY_REJECTIONS,
    )
    if result.outcome != "anticipated_rejection":
        _measurement(result, ValidatedResponse)
    return True


def run_quality_phase(
    executor: ProbeExecutor,
    tokenizer: EmbedTokenizer,
    passages: Sequence[Passage],
    queries: Sequence[Query],
    *,
    hosted_delta: int,
    expected_dimension: int | None,
) -> QualityState:
    validate_dataset(passages, queries)
    contracts = load_contracts()
    embed_contract = contracts.for_role("embed")
    rerank_contract = contracts.for_role("rerank")
    passage_vectors = {}
    offset = 0

    for number, size in enumerate((4, 4, 4, 4, 2), 1):
        batch = passages[offset : offset + size]
        offset += size
        texts = [item.text for item in batch]
        request = build_embed_batch_request(
            embed_contract, texts, input_type="passage", truncate="NONE"
        )
        result = executor.call(
            f"quality-passages-{number:02d}",
            11 + number,
            request,
            kind="embed",
            expected_count=size,
            expected_dimension=expected_dimension,
        )
        _calibrate(result, tokenizer, texts, "passage", hosted_delta)
        measurement = _measurement(result, EmbeddingMeasurement)
        for item, vector in zip(batch, measurement.vectors_by_input):
            passage_vectors[item.passage_id] = vector

    query_vectors = {}
    for number in range(1, 4):
        batch = queries[(number - 1) * 4 : number * 4]
        texts = [item.text for item in batch]
        request = build_embed_batch_request(
            embed_contract, texts, input_type="query", truncate="NONE"
        )
        result = executor.call(
            f"quality-queries-{number:02d}",
            16 + number,
            request,
            kind="embed",
            expected_count=4,
            expected_dimension=expected_dimension,
        )
        _calibrate(result, tokenizer, texts, "query", hosted_delta)
        measurement = _measurement(result, EmbeddingMeasurement)
        for item, vector in zip(batch, measurement.vectors_by_input):
            query_vectors[item.query_id] = vector

    passages_by_id = {item.passage_id: item for item in passages}
    outcomes = []
    for index, query in enumerate(queries):
        full_ranking = rank_passages(query_vectors[query.query_id], passages, passage_vectors)
        candidates = select_dense_candidates(full_ranking)
        if len(candidates) != 6:
            raise ValueError("Every quality query must select exactly six dense candidates")
        request = build_rerank_candidates_request(
            rerank_contract,
            query.text,
            [passages_by_id[item.passage_id].text for item in candidates],
            truncate="NONE",
        )
        result = executor.call(
            f"quality-rerank-{query.query_id}",
            20 + index,
            request,
            kind="rerank",
            expected_count=6,
        )
        measurement = _measurement(result, ValidatedResponse)
        outcome = build_query_outcome(query, full_ranking, measurement.data["rankings"])
        outcomes.append(outcome)

    return QualityState(
        passage_vectors=passage_vectors,
        outcomes=outcomes,
        language_summaries=summarize_all_languages(outcomes),
    )


def run_procedure(
    executor: ProbeExecutor,
    tokenizer: EmbedTokenizer,
    passages: Sequence[Passage],
    queries: Sequence[Query],
    *,
    expected_dimension: int | None,
) -> ProcedureOutcome:
    if executor.results:
        raise ValueError("run_procedure requires a fresh executor with zero prior attempts")
    contract = None
    quality = None
    try:
        contract = run_contract_phase(executor, tokenizer, expected_dimension=expected_dimension)
        quality = run_quality_phase(
            executor,
            tokenizer,
            passages,
            queries,
            hosted_delta=contract.hosted_delta,
            expected_dimension=expected_dimension,
        )
    except ProcedureStopped as exc:
        executor.stop()
        return ProcedureOutcome(list(executor.results), contract, quality, False, str(exc))
    except (ResponseValidationError, ValueError) as exc:
        executor.stop()
        return ProcedureOutcome(list(executor.results), contract, quality, False, str(exc))
    return ProcedureOutcome(list(executor.results), contract, quality, True, None)


CONTINUATION_SLOT = 10


def run_remaining_procedure(
    executor: ProbeExecutor,
    tokenizer: EmbedTokenizer,
    passages: Sequence[Passage],
    queries: Sequence[Query],
    *,
    expected_dimension: int | None,
    known_hosted_delta: int,
) -> ProcedureOutcome:
    """Slots 10–31 only: rerank capacity plus the multilingual quality phase.

    Batch-ladder and token-boundary evidence lives in an earlier authorized proof root;
    `known_hosted_delta` is re-validated against every embed response by calibration.
    """
    if executor.results:
        raise ValueError("run_remaining_procedure requires a fresh executor with zero prior attempts")
    if type(known_hosted_delta) is not int or known_hosted_delta < 0:
        raise ValueError("known_hosted_delta must be a nonnegative integer")
    contract = None
    quality = None
    try:
        rerank_30_passed = run_rerank_capacity_phase(executor)
        contract = ContractState(
            hosted_delta=known_hosted_delta,
            largest_successful_batch=0,
            batch_four_passed=False,
            rerank_30_passed=rerank_30_passed,
        )
        quality = run_quality_phase(
            executor,
            tokenizer,
            passages,
            queries,
            hosted_delta=known_hosted_delta,
            expected_dimension=expected_dimension,
        )
    except ProcedureStopped as exc:
        executor.stop()
        return ProcedureOutcome(list(executor.results), contract, quality, False, str(exc))
    except (ResponseValidationError, ValueError) as exc:
        executor.stop()
        return ProcedureOutcome(list(executor.results), contract, quality, False, str(exc))
    return ProcedureOutcome(list(executor.results), contract, quality, True, None)


ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests/fixtures/nim/embed_rerank"
REPLAY_ROOT = ROOT / "storage"
LIVE_SETTINGS_ROOT = ROOT / "storage"
TOKENIZER_ASSETS = ROOT / "storage/p0-t05-tokenizer"
TOKENIZER_PREFLIGHT = ROOT / "storage/p0-t05-tokenizer-preflight.json"
LIVE_PROOF = ROOT / "proof/P0"
OFFLINE_LOG = LIVE_PROOF / "t05_offline_check.log"
REPLAY_LOG = LIVE_PROOF / "t05_fixture_replay.log"
REPLAY_SUCCESS = "Offline capability replay passed; 31 probes; zero hosted calls."
OFFLINE_SUCCESS = "Offline P0-T05 checks passed; zero hosted calls."
OFFLINE_COMMAND = (
    "set -o pipefail; conda run -n cv python scripts/check.py 2>&1 | "
    "tee proof/P0/t05_offline_check.log && printf '%s\\n' "
    "'Offline P0-T05 checks passed; zero hosted calls.' | tee -a proof/P0/t05_offline_check.log"
)
REPLAY_COMMAND = (
    "set -o pipefail; conda run -n cv python -m apps.api.probe_model_capabilities "
    "--output storage/p0-t05-replay 2>&1 | tee proof/P0/t05_fixture_replay.log"
)
LIVE_COMMAND = (
    "CITERAG_ALLOW_LIVE_NIM=true "
    "CITERAG_LIVE_CALL_REASON='P0-T05 embedding/rerank contract and multilingual quality measurement' "
    "conda run -n cv python -m apps.api.probe_model_capabilities --live "
    "--settings storage/p0-t05-live.yaml --proof proof/P0/t05_run4 "
    "--from-slot 10 --known-hosted-delta 0"
)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="run separately authorized hosted procedure")
    parser.add_argument("--settings", type=Path, default=ROOT / "storage/p0-t05-live.yaml")
    parser.add_argument(
        "--output", type=Path, default=REPLAY_ROOT / "p0-t05-replay", help="fresh replay output only"
    )
    parser.add_argument(
        "--proof",
        type=Path,
        default=LIVE_PROOF,
        help="fresh live proof root beneath proof/P0 (default: proof/P0)",
    )
    parser.add_argument(
        "--from-slot",
        type=int,
        default=1,
        help="first budget slot to run: 1 for the full procedure, 10 for the rerank+quality continuation",
    )
    parser.add_argument(
        "--known-hosted-delta",
        type=int,
        default=None,
        help="hosted-delta calibrated by an earlier authorized run; required when --from-slot is 10",
    )
    return parser


def _secrets() -> tuple[str, ...]:
    value = os.environ.get("NVIDIA_API_KEY", "")
    return (value,) if value else ()


def _git_sha() -> str:
    return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()


def _git_dirty() -> bool:
    return bool(subprocess.check_output(["git", "status", "--porcelain"], cwd=ROOT, text=True).strip())


def _runtime() -> dict[str, Any]:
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


def _load_strict_json(path: Path) -> Any:
    def reject_constant(value):
        raise ValueError(f"Non-finite JSON constant: {value}")

    return json.loads(path.read_text(encoding="utf-8"), parse_constant=reject_constant)


def _print_results(results) -> None:
    for result in results:
        print(
            f"{result.sequence:02d} slot={result.budget_slot:02d} "
            f"{result.probe_id}: {result.outcome}"
        )


def _replay(output: Path) -> int:
    settings = load_settings(ROOT / "config/settings.yaml", environ={})
    if not settings.fixtures_only:
        raise ConfigurationError("Offline replay requires tracked fixtures_only: true")
    resolved = output.resolve()
    if resolved == REPLAY_ROOT.resolve() or not resolved.is_relative_to(REPLAY_ROOT.resolve()):
        raise ValueError("Replay output must be a fresh directory beneath ignored storage/")
    if resolved.exists():
        raise FileExistsError(f"Replay output already exists: {resolved}")

    def persist(result: ProbeResult) -> None:
        write_probe_result(
            {**result.to_dict(), "synthetic": True},
            resolved / "responses",
            secrets=_secrets(),
        )

    executor = ProbeExecutor(ProbeFixtureSender(FIXTURES), live=False, on_result=persist)
    outcome = run_procedure(
        executor,
        FixtureEmbedTokenizer(),
        load_corpus(FIXTURES / "corpus.jsonl"),
        load_queries(FIXTURES / "queries.jsonl"),
        expected_dimension=None,
    )
    _print_results(outcome.results)
    manifest_hash = hashlib.sha256((FIXTURES / "manifest.json").read_bytes()).hexdigest()
    print(f"Fixture manifest SHA-256: {manifest_hash}")
    if not outcome.complete or len(outcome.results) != MAX_HOSTED_CALLS:
        raise ValueError(outcome.error or "Offline replay did not complete all 31 probes")
    print(REPLAY_SUCCESS)
    return 0


def _load_live_settings(path: Path) -> Settings:
    resolved = path.resolve()
    if not resolved.is_relative_to(LIVE_SETTINGS_ROOT.resolve()):
        raise HostedCallError("Live settings must be an ignored file beneath storage/")
    settings = load_settings(resolved)
    if settings.fixtures_only:
        raise HostedCallError("Live procedure requires fixtures_only: false")
    assert_live_reason(settings, expected_reason=LIVE_REASON)
    return settings


def _read_successful_logs() -> None:
    try:
        offline_text = OFFLINE_LOG.read_text(encoding="utf-8")
        replay_text = REPLAY_LOG.read_text(encoding="utf-8")
    except OSError as exc:
        raise ValueError("Successful offline/replay logs are required before live") from exc
    if OFFLINE_SUCCESS not in offline_text:
        raise ValueError("Successful P0-T05 offline check log is required before live")
    if REPLAY_SUCCESS not in replay_text:
        raise ValueError("Successful 31-probe offline replay log is required before live")
    manifest_hash = hashlib.sha256((FIXTURES / "manifest.json").read_bytes()).hexdigest()
    if f"Fixture manifest SHA-256: {manifest_hash}" not in replay_text:
        raise ValueError("Replay log lacks current fixture manifest SHA-256 review marker")


def _load_live_tokenizer():
    if not TOKENIZER_ASSETS.resolve().is_relative_to(LIVE_SETTINGS_ROOT.resolve()):
        raise ValueError("Tokenizer assets must remain beneath ignored storage/")
    if not TOKENIZER_PREFLIGHT.resolve().is_relative_to(LIVE_SETTINGS_ROOT.resolve()):
        raise ValueError("Tokenizer preflight must remain beneath ignored storage/")
    metadata = _load_strict_json(TOKENIZER_PREFLIGHT)
    if not isinstance(metadata, dict):
        raise ValueError("Tokenizer preflight must be a JSON object")
    tokenizer = load_pinned_embed_tokenizer(TOKENIZER_ASSETS)
    expected = {
        **tokenizer.metadata(),
        "boundary_preflight_hosted_delta_zero": metadata.get(
            "boundary_preflight_hosted_delta_zero"
        ),
    }
    if metadata != expected:
        raise ValueError("Tokenizer preflight differs from current pinned local assets/runtime")
    return tokenizer, metadata


def _prepare_live_output(root: Path) -> Path:
    responses = root / "embed_rerank_responses"
    final_paths = [
        root / "tokenizer_preflight.json",
        root / "model_limits.md",
        root / "multilingual_probe.md",
        root / "multilingual_samples.jsonl",
    ]
    if responses.exists() or any(path.exists() for path in final_paths):
        raise FileExistsError("P0-T05 live proof already exists; automatic rerun is forbidden")
    root.mkdir(parents=True, exist_ok=True)
    responses.mkdir()
    return responses


_PROOF_PREREQUISITES = (
    "model_responses/embed.json",
    "model_responses/rerank.json",
    "mistral_model_responses/embed.json",
    "mistral_model_responses/rerank.json",
    "t05_offline_check.log",
    "t05_fixture_replay.log",
)


def _stage_proof_prerequisites(proof_root: Path) -> None:
    """Copy immutable P0-T04 history and successful gate logs byte-for-byte into a fresh proof root."""
    for relative in _PROOF_PREREQUISITES:
        source = LIVE_PROOF / relative
        target = proof_root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(source.read_bytes())


def _resolve_live_proof(proof_root: Path) -> Path:
    resolved = proof_root.resolve()
    if not resolved.is_relative_to(LIVE_PROOF.resolve()):
        raise ValueError("Live proof root must be a directory beneath proof/P0")
    return resolved


def _validate_live_plan(from_slot: int, known_hosted_delta: int | None) -> None:
    if type(from_slot) is not int or from_slot not in {1, CONTINUATION_SLOT}:
        raise ValueError("--from-slot must be 1 (full procedure) or 10 (rerank+quality continuation)")
    if from_slot == CONTINUATION_SLOT and (type(known_hosted_delta) is not int or known_hosted_delta < 0):
        raise ValueError("--from-slot 10 requires --known-hosted-delta from an earlier authorized run")
    if from_slot == 1 and known_hosted_delta is not None:
        raise ValueError("--known-hosted-delta is only valid with --from-slot 10")


def _live(
    settings_path: Path,
    proof_root: Path = LIVE_PROOF,
    *,
    from_slot: int = 1,
    known_hosted_delta: int | None = None,
) -> int:
    settings = _load_live_settings(settings_path)
    _read_successful_logs()
    tokenizer, tokenizer_metadata = _load_live_tokenizer()
    resolved_proof = _resolve_live_proof(proof_root)
    _validate_live_plan(from_slot, known_hosted_delta)
    manifest = _load_strict_json(FIXTURES / "manifest.json")
    passages = load_corpus(FIXTURES / "corpus.jsonl")
    queries = load_queries(FIXTURES / "queries.jsonl")
    responses = _prepare_live_output(resolved_proof)
    _stage_proof_prerequisites(resolved_proof)

    def persist(result: ProbeResult) -> None:
        write_probe_result(result.to_dict(), responses, secrets=_secrets())

    with HttpxSender(settings, expected_reason=LIVE_REASON) as sender:
        executor = ProbeExecutor(
            sender,
            live=True,
            secrets=_secrets(),
            on_result=persist,
        )
        if from_slot == 1:
            outcome = run_procedure(
                executor,
                tokenizer,
                passages,
                queries,
                expected_dimension=NATIVE_EMBED_DIMENSION,
            )
        else:
            outcome = run_remaining_procedure(
                executor,
                tokenizer,
                passages,
                queries,
                expected_dimension=NATIVE_EMBED_DIMENSION,
                known_hosted_delta=known_hosted_delta,
            )

    artifacts = [result.to_dict() for result in outcome.results]
    paths = {
        result.probe_id: responses / f"{result.sequence:02d}-{result.probe_id}.json"
        for result in outcome.results
    }
    paths["tokenizer_preflight"] = write_tokenizer_metadata(
        tokenizer_metadata,
        resolved_proof / "tokenizer_preflight.json",
        secrets=_secrets(),
    )
    runtime = {
        **_runtime(),
        "hosted_delta": outcome.contract.hosted_delta if outcome.contract else None,
        "procedure_error": outcome.error,
    }
    write_model_limits_report(
        artifacts,
        paths,
        tokenizer_metadata,
        resolved_proof / "model_limits.md",
        runtime=runtime,
        secrets=_secrets(),
    )
    quality_outcomes = outcome.quality.outcomes if outcome.quality else []
    quality_summaries = outcome.quality.language_summaries if outcome.quality else {}
    quality_paths = {key: value for key, value in paths.items() if key != "tokenizer_preflight"}
    if quality_outcomes:
        quality_paths["multilingual_samples"] = write_jsonl(
            quality_outcomes,
            resolved_proof / "multilingual_samples.jsonl",
            secrets=_secrets(),
        )
    write_multilingual_report(
        quality_outcomes,
        quality_summaries,
        manifest,
        quality_paths,
        resolved_proof / "multilingual_probe.md",
        runtime=runtime,
        secrets=_secrets(),
    )
    _print_results(outcome.results)
    if not outcome.complete:
        print(f"Live procedure incomplete: {redact(outcome.error, secrets=_secrets())}")
        return 2
    print(
        f"Live capability procedure complete; {len(outcome.results)} probes; "
        "independent verification required."
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.live:
            return _live(
                args.settings,
                args.proof,
                from_slot=args.from_slot,
                known_hosted_delta=args.known_hosted_delta,
            )
        return _replay(args.output)
    except (ConfigurationError, ContractError, HostedCallError, OSError, RuntimeError, ValueError) as exc:
        print(f"ERROR: {redact(str(exc), secrets=_secrets())}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
