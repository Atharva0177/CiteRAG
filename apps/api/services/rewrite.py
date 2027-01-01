"""P3-T01: conditional query rewrite (PRD §6/§7.4 FR-RET-1, D-F03/D-F06).

Rewrites the latest question into a standalone retrieval query with the
frozen Lightning role (``config/models.yaml`` roles.rewrite: temperature
0.1, max_tokens 128, thinking off) ONLY when the conversation has prior
turns or the question is under-specified — an unnecessary rewrite spends
zero hosted calls.

Scope safety is structural: this module takes no collection, document, or
filter parameters, and the request body carries only ``model``, ``messages``,
``temperature``, ``max_tokens``, ``stream``, and ``chat_template_kwargs``.
Retrieval scope is set by the chat route; history cannot broaden it.

Every failure mode falls back safely to the original question:
``not_needed`` (condition unmet), ``unavailable`` (no gateway),
``hosted_call_failed`` (transport/outage), ``invalid_response`` (malformed
or policy-violating output: empty, multiline, too long).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_PROMPT_PATH = REPO_ROOT / "config" / "prompts" / "rewrite.txt"
DEFAULT_MODELS_PATH = REPO_ROOT / "config" / "models.yaml"

# Last-few-turns window (D-F06): bound history size and per-message size so
# the rewrite prompt stays short and hostile history cannot flood it.
HISTORY_MESSAGE_CAP = 6
HISTORY_MESSAGE_CHAR_CAP = 1000
MAX_STANDALONE_QUERY_CHARS = 500

_ROLES = {"user", "assistant"}

# Under-specified heuristic (D-F06): anaphora in the question languages this
# repo serves (English, Devanagari/Hindi) plus follow-up openers.
_ANAPHORA_RE = re.compile(
    r"\b(it|its|this|that|these|those|they|them|their|he|she|her|him)\b",
    re.IGNORECASE,
)
_DEVANAGARI_ANAPHORA_RE = re.compile(r"(यह|वह|इस|उस|उसे|उनका|इन)")
_FOLLOWUP_RE = re.compile(
    r"^\s*(why|how about|what about|and|also|but|so|then)\b",
    re.IGNORECASE,
)
_VERSION_RE = re.compile(r"^#\s*version:\s*(\S+)\s*$", re.MULTILINE)


class RewritePromptError(ValueError):
    """Rewrite prompt file is missing, unversioned, or empty."""


class RewriteConfigError(ValueError):
    """Rewrite request settings are missing or malformed in models config."""


@dataclass(frozen=True)
class RewritePrompt:
    """Versioned rewriter prompt; comments (# lines) stay out of the body."""

    version: str
    template: str


@dataclass(frozen=True)
class RewriteSettings:
    """Frozen rewrite request settings traced to config/models.yaml."""

    model: str
    temperature: float
    max_tokens: int
    enable_thinking: bool


@dataclass(frozen=True)
class RewriteDecision:
    """Outcome of one rewrite attempt; no scope fields, ever (D-F06)."""

    performed: bool
    status: str
    trigger: str | None = None
    reason: str | None = None
    original_question: str = ""
    standalone_query: str = ""
    model: str | None = None
    prompt_version: str | None = None
    usage: Any = None
    latency_ms: float | None = None
    gateway_calls: int = 0


def load_rewrite_prompt(path: Path | str = DEFAULT_PROMPT_PATH) -> RewritePrompt:
    """Load the versioned prompt; the ``# version:`` header is mandatory."""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError as exc:
        raise RewritePromptError(f"cannot read rewrite prompt {path}: {exc}") from exc
    match = _VERSION_RE.search(text)
    if match is None:
        raise RewritePromptError(f"rewrite prompt {path} is missing a '# version:' header")
    body = "\n".join(
        line for line in text.splitlines() if not line.lstrip().startswith("#")
    ).strip()
    if not body:
        raise RewritePromptError(f"rewrite prompt {path} has an empty body")
    return RewritePrompt(version=match.group(1), template=body)


def load_rewrite_settings(path: Path | str = DEFAULT_MODELS_PATH) -> RewriteSettings:
    """Load roles.rewrite settings from the frozen models config."""
    try:
        raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
        role = raw["roles"]["rewrite"]
        request = role["request"]
        return RewriteSettings(
            model=str(role["model"]),
            temperature=float(request["temperature"]),
            max_tokens=int(request["max_tokens"]),
            enable_thinking=bool(request["enable_thinking"]),
        )
    except (OSError, yaml.YAMLError, KeyError, TypeError, ValueError) as exc:
        raise RewriteConfigError(f"cannot load rewrite settings from {path}: {exc}") from exc


def looks_under_specified(question: str) -> bool:
    """True when the question cannot stand alone for retrieval."""
    stripped = question.strip()
    if not stripped or len(stripped.split()) < 3:
        return True
    if _FOLLOWUP_RE.match(stripped):
        return True
    if _ANAPHORA_RE.search(stripped):
        return True
    return bool(_DEVANAGARI_ANAPHORA_RE.search(stripped))


def needs_rewrite(question: str, *, has_prior_turns: bool) -> tuple[bool, str | None]:
    """D-F06 condition: prior turns OR an under-specified question."""
    if has_prior_turns:
        return (True, "prior_turns")
    if looks_under_specified(question):
        return (True, "under_specified")
    return (False, None)


def _history_window(history: Any) -> list[dict[str, str]]:
    """Clipped, role-filtered last ``HISTORY_MESSAGE_CAP`` messages."""
    window: list[dict[str, str]] = []
    for message in history:
        if not isinstance(message, dict):
            continue
        role = message.get("role")
        content = message.get("content")
        if role not in _ROLES or not isinstance(content, str) or not content.strip():
            continue
        window.append({"role": role, "content": content[:HISTORY_MESSAGE_CHAR_CAP]})
    return window[-HISTORY_MESSAGE_CAP:]


def build_rewrite_body(
    question: str,
    history: Any,
    *,
    prompt: RewritePrompt,
    settings: RewriteSettings,
) -> dict[str, Any]:
    """Frozen rewrite request body; carries no scope fields (D-F06)."""
    return {
        "model": settings.model,
        "messages": [
            {"role": "system", "content": prompt.template},
            *[{"role": m["role"], "content": m["content"]} for m in _history_window(history)],
            {"role": "user", "content": question},
        ],
        "temperature": settings.temperature,
        "max_tokens": settings.max_tokens,
        "stream": False,
        "chat_template_kwargs": {"enable_thinking": settings.enable_thinking},
    }


def _extract_content(result_body: Any) -> str | None:
    """Pull the assistant text out of an OpenAI-shaped chat body, or None."""
    if not isinstance(result_body, dict):
        return None
    choices = result_body.get("choices")
    if not isinstance(choices, list) or not choices:
        return None
    choice = choices[0]
    if not isinstance(choice, dict):
        return None
    message = choice.get("message")
    if not isinstance(message, dict):
        return None
    content = message.get("content")
    if not isinstance(content, str):
        return None
    return content


def rewrite_question(
    question: str,
    history: Any = (),
    *,
    gateway: Any = None,
    prompt_path: Path | str = DEFAULT_PROMPT_PATH,
    models_path: Path | str = DEFAULT_MODELS_PATH,
) -> RewriteDecision:
    """Rewrite ``question`` into a standalone query, or fall back to it.

    The gateway is the injected ``HostedCallGateway`` (D-F10 sole hosted
    path); with ``gateway=None`` the attempt is reported ``unavailable``
    with zero calls. The original question is always retained in
    ``original_question`` for display/audit (PRD §8).
    """
    prompt = load_rewrite_prompt(prompt_path)
    settings = load_rewrite_settings(models_path)
    history = list(history) if history is not None else []
    triggered, trigger = needs_rewrite(question, has_prior_turns=bool(history))
    if not triggered:
        return RewriteDecision(
            performed=False,
            status="not_needed",
            trigger=None,
            reason=None,
            original_question=question,
            standalone_query=question,
            prompt_version=prompt.version,
            gateway_calls=0,
        )
    if gateway is None:
        return RewriteDecision(
            performed=False,
            status="unavailable",
            trigger=trigger,
            reason="no_gateway",
            original_question=question,
            standalone_query=question,
            prompt_version=prompt.version,
            gateway_calls=0,
        )

    body = build_rewrite_body(question, history, prompt=prompt, settings=settings)
    result = gateway.call("rewrite", body)
    if not result.ok:
        kind = "hosted_call_failed"
        if isinstance(result.error, dict):
            kind = str(result.error.get("kind") or kind)
        return RewriteDecision(
            performed=False,
            status="hosted_call_failed",
            trigger=trigger,
            reason=kind,
            original_question=question,
            standalone_query=question,
            model=settings.model,
            prompt_version=prompt.version,
            latency_ms=result.latency_ms,
            gateway_calls=1,
        )

    content = _extract_content(result.body)
    if content is None:
        return RewriteDecision(
            performed=False,
            status="invalid_response",
            trigger=trigger,
            reason="malformed response body",
            original_question=question,
            standalone_query=question,
            model=settings.model,
            prompt_version=prompt.version,
            usage=None,
            latency_ms=result.latency_ms,
            gateway_calls=1,
        )
    standalone = content.strip()
    if not standalone:
        invalid = "empty rewrite output"
    elif "\n" in standalone:
        invalid = "multiline rewrite output"
    elif len(standalone) > MAX_STANDALONE_QUERY_CHARS:
        invalid = f"rewrite output too long (exceeds {MAX_STANDALONE_QUERY_CHARS} characters)"
    else:
        invalid = None
    if invalid is not None:
        return RewriteDecision(
            performed=False,
            status="invalid_response",
            trigger=trigger,
            reason=invalid,
            original_question=question,
            standalone_query=question,
            model=settings.model,
            prompt_version=prompt.version,
            usage=None,
            latency_ms=result.latency_ms,
            gateway_calls=1,
        )

    # Frozen prompt rule 5: a standalone question must be repeated unchanged.
    # Incident 2027-01-01: with prior turns in history the rewrite model
    # sometimes ANSWERS the question instead ("how long is the meal break"
    # -> "45 minutes"; "what is the meal reimbursement" -> a fabricated
    # "capped at 150,000 KRW per month"), and retrieval then runs against
    # the answer fragment. For a question that is already standalone the
    # original IS the safe query — discard the model output, never trust it.
    if not looks_under_specified(question):
        return RewriteDecision(
            performed=False,
            status="standalone_question_kept",
            trigger=trigger,
            reason="question already standalone; rewrite output discarded",
            original_question=question,
            standalone_query=question,
            model=settings.model,
            prompt_version=prompt.version,
            usage=None,
            latency_ms=result.latency_ms,
            gateway_calls=1,
        )

    usage = result.body.get("usage") if isinstance(result.body, dict) else None
    return RewriteDecision(
        performed=True,
        status="performed",
        trigger=trigger,
        reason=None,
        original_question=question,
        standalone_query=standalone,
        model=settings.model,
        prompt_version=prompt.version,
        usage=usage,
        latency_ms=result.latency_ms,
        gateway_calls=1,
    )