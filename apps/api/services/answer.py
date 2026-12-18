"""P4-T01: grounded answer request build + output parse (PRD §6/§7.5, D-F03/D-F07).

Zero hosted calls live in this module. It:

- loads the versioned answer prompts (``config/prompts/answer_v1.txt`` and
  ``answer_strict_v1.txt``; the ``# version:`` header is mandatory, comments
  stay out of the body — same convention as the rewrite prompt);
- traces the frozen ``roles.answer`` settings from ``config/models.yaml``
  (nemotron-3.5-super-vl-120b-a12b, reasoning off, temperature at/near 0,
  PRD-named fallback recorded);
- builds the answer request body with the P0-proven ``response_format``
  json_schema control (``apps/api/nim_gateway/roles.py`` ANSWER_SCHEMA);
- parses model output strictly and validates it against the exact PRD §10 /
  D-F07 contract (``apps/api/schemas/answer.py``).

JSON repair (exactly one attempt, P4-T02), verification (P4-T03/04), and the
removal/regeneration policy (P4-T05) layer on top of this module; nothing
here calls a gateway, so the test suite spends no quota.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from apps.api.nim_gateway.roles import ANSWER_SCHEMA
from apps.api.schemas.answer import AnswerPayload, AnswerSchemaError, validate_answer_payload

__all__ = [
    "AnswerSchemaError",
    "AnswerPromptError",
    "AnswerConfigError",
    "AnswerPrompt",
    "AnswerSettings",
    "load_answer_prompt",
    "load_answer_settings",
    "format_labeled_context",
    "build_answer_body",
    "parse_answer_output",
    "answer_config_identity",
]

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_PROMPT_PATH = REPO_ROOT / "config" / "prompts" / "answer_v1.txt"
DEFAULT_STRICT_PROMPT_PATH = REPO_ROOT / "config" / "prompts" / "answer_strict_v1.txt"
DEFAULT_MODELS_PATH = REPO_ROOT / "config" / "models.yaml"

_VERSION_RE = re.compile(r"^#\s*version:\s*(\S+)\s*$", re.MULTILINE)
# Reasoning-off values observed/accepted for the answer role (D-F03: off).
_REASONING_OFF = {None, "none", "min", 0, False}


class AnswerPromptError(ValueError):
    """Answer prompt file is missing, unversioned, or empty."""


class AnswerConfigError(ValueError):
    """Answer request settings are missing or malformed in models config."""


@dataclass(frozen=True)
class AnswerPrompt:
    """Versioned answer prompt; comments (# lines) stay out of the body."""

    version: str
    template: str


@dataclass(frozen=True)
class AnswerSettings:
    """Frozen answer request settings traced to config/models.yaml roles.answer."""

    model: str
    temperature: float
    max_tokens: int
    reasoning_effort: Any
    reasoning_off: bool
    fallback_model: str | None


def load_answer_prompt(path: Path | str = DEFAULT_PROMPT_PATH) -> AnswerPrompt:
    """Load a versioned answer prompt; the ``# version:`` header is mandatory."""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError as exc:
        raise AnswerPromptError(f"cannot read answer prompt {path}: {exc}") from exc
    match = _VERSION_RE.search(text)
    if match is None:
        raise AnswerPromptError(f"answer prompt {path} is missing a '# version:' header")
    body = "\n".join(
        line for line in text.splitlines() if not line.lstrip().startswith("#")
    ).strip()
    if not body:
        raise AnswerPromptError(f"answer prompt {path} has an empty body")
    return AnswerPrompt(version=match.group(1), template=body)


def load_answer_settings(path: Path | str = DEFAULT_MODELS_PATH) -> AnswerSettings:
    """Load roles.answer settings from the frozen models config."""
    try:
        raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
        role = raw["roles"]["answer"]
        request = role["request"]
        fallback = role.get("fallback") or {}
        effort = request["reasoning_effort"]
        return AnswerSettings(
            model=str(role["model"]),
            temperature=float(request["temperature"]),
            max_tokens=int(request["max_tokens"]),
            reasoning_effort=effort,
            reasoning_off=effort in _REASONING_OFF,
            fallback_model=str(fallback["model"]) if fallback.get("model") else None,
        )
    except (OSError, yaml.YAMLError, KeyError, TypeError, ValueError) as exc:
        raise AnswerConfigError(f"cannot load answer settings from {path}: {exc}") from exc


def format_labeled_context(chunks: Iterable[Any]) -> str:
    """Render assembled context for the prompt.

    Accepts ``(label, text)`` pairs or objects with ``label``/``text``
    attributes (``apps/api/services/context.py`` ContextChunk). Labeled chunks
    render as ``"C1: ..."`` (citable); neighbor chunks (``label=None``) render
    with an explicit not-citable marker so the model never cites them.
    """
    lines: list[str] = []
    for chunk in chunks:
        if isinstance(chunk, tuple):
            label, text = chunk
        else:
            label, text = getattr(chunk, "label", None), getattr(chunk, "text", "")
        text = str(text)
        if label:
            lines.append(f"{label}: {text}")
        else:
            lines.append(f"[neighbor, not citable] {text}")
    return "\n".join(lines)


def build_answer_body(
    question: str,
    context: Sequence[Any],
    *,
    prompt: AnswerPrompt,
    settings: AnswerSettings,
    strict: bool = False,
) -> dict[str, Any]:
    """Frozen answer request body (PRD §6, D-F03; response_format per P0 evidence).

    ``strict=True`` selects the stricter regeneration prompt path (FR-VER-4);
    the caller passes the strict prompt itself — this flag only names the
    response_format schema for traceability.
    """
    user_content = f"Question: {question}\n\nContext:\n{format_labeled_context(context)}"
    schema_name = "answer_strict_v1" if strict else "answer_v1"
    return {
        "model": settings.model,
        "messages": [
            {"role": "system", "content": prompt.template},
            {"role": "user", "content": user_content},
        ],
        "temperature": settings.temperature,
        "max_tokens": settings.max_tokens,
        "reasoning_effort": settings.reasoning_effort,
        "stream": False,
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": schema_name, "strict": True, "schema": ANSWER_SCHEMA},
        },
    }


def parse_answer_output(content: str) -> AnswerPayload:
    """Strictly parse and validate one model output.

    Syntax errors and contract violations both raise ``AnswerSchemaError``
    (with distinct messages); model-provided content is treated as inert data
    and never executed. Exactly one repair attempt is P4-T02's job, not here.
    """
    try:
        payload = json.loads(content)
    except (json.JSONDecodeError, TypeError) as exc:
        raise AnswerSchemaError(f"invalid JSON in answer output: {exc}") from exc
    return validate_answer_payload(payload)


def answer_config_identity(
    prompt_version: str, settings: AnswerSettings
) -> dict[str, Any]:
    """Traceable identity for one answer config (D-F03: changes need an eval run)."""
    return {
        "prompt_version": prompt_version,
        "model": settings.model,
        "temperature": settings.temperature,
        "max_tokens": settings.max_tokens,
        "reasoning_effort": settings.reasoning_effort,
        "reasoning_off": settings.reasoning_off,
        "fallback_model": settings.fallback_model,
    }