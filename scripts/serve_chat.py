"""uvicorn launcher for the live chat API with production services wired in.

``apps.api.main.create_app_from_env`` leaves ``chat_services`` unset, so the
SSE chat route would emit ``chat_services_not_configured``; this launcher
injects ``default_chat_services`` (the EmbedRoutingGateway local embed+rerank
route, D-P4-04/D-P4-05).

Live hosted calls are OFF unless ``--allow-live`` is passed, and the flag is
enforced in code: without it the launcher pins ``fixtures_only=True`` and
``allow_live_nim=False`` regardless of settings.yaml or environment overrides,
so a stray ``allow_live_nim`` can never spend hosted quota from this launcher.
With the flag the configuration mirrors the answer-corpus driver's approved-run
pattern (packages/eval/run_answer_draft.py): fixtures_only=False,
allow_live_nim=True, and the frozen LIVE_REASON, with NVIDIA_API_KEY read from
the environment (never printed). Without the flag the server still starts and
serves every non-chat route; streamed chat questions are rejected by the
existing hosted-call guard with an explicit error.

Usage:
    python scripts/serve_chat.py --port 8377                  # fixtures mode
    python scripts/serve_chat.py --port 8377 --allow-live     # live chat allowed

Requires DATABASE_URL; with --allow-live also NVIDIA_API_KEY and the local
embed/rerank servers (scripts/local_model_ctl.py ensure embed|rerank).
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def build_app(*, allow_live: bool):
    from apps.api.config import load_settings
    from apps.api.db.repository import PsycopgRepository
    from apps.api.main import create_app
    from apps.api.services.chat_orchestrator import default_chat_services

    dsn = os.environ.get("DATABASE_URL", "")
    if not dsn:
        raise RuntimeError("DATABASE_URL is required (dev identity is not auth)")

    settings = load_settings()
    if allow_live:
        from dataclasses import replace

        from apps.api.hosted_calls import assert_hosted_call_allowed
        from apps.api.nim_gateway.transport import LIVE_REASON, assert_live_reason

        api_key = os.environ.get("NVIDIA_API_KEY", "")
        if not api_key:
            raise RuntimeError("--allow-live requires NVIDIA_API_KEY in the environment")
        settings = replace(
            settings,
            fixtures_only=False,
            allow_live_nim=True,
            live_call_reason=LIVE_REASON,
            nim_api_key=api_key,
        )
        # Same guards the corpus driver runs before spending quota.
        assert_hosted_call_allowed(settings)
        assert_live_reason(settings)
    else:
        from dataclasses import replace

        # Enforce the documented contract: fixtures-only unless --allow-live,
        # independent of settings.yaml or environment overrides.
        settings = replace(settings, fixtures_only=True, allow_live_nim=False)

    from apps.api.repositories.vector_store import QdrantStore

    qdrant_url = os.environ.get("CITERAG_QDRANT_URL", "http://127.0.0.1:6333")
    return create_app(
        settings,
        PsycopgRepository(dsn),
        chat_services=default_chat_services(settings),
        vector_store=QdrantStore(qdrant_url),
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8377)
    parser.add_argument(
        "--allow-live",
        action="store_true",
        help="permit hosted answer/rewrite/verify calls for chat questions (requires NVIDIA_API_KEY)",
    )
    args = parser.parse_args()

    import uvicorn

    uvicorn.run(build_app(allow_live=args.allow_live), host=args.host, port=args.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())