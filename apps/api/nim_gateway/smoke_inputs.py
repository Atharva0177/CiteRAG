"""Non-confidential P0 smoke inputs shared by fixture replay and authorized live runs."""

from apps.api.nim_gateway.contracts import ContractCatalog, Role
from apps.api.nim_gateway.roles import (
    RequestSpec,
    build_answer_request,
    build_embed_request,
    build_rerank_request,
    build_rewrite_request,
    build_verify_request,
)

EMBED_TEXT = "What makes a citation verifiable?"
RERANK_QUERY = "What does a GPU accelerate?"
RERANK_PASSAGES = ("A GPU accelerates parallel math.", "Rerankers score query-passage pairs.")
REWRITE_PRIOR_USER = "How do I speed up matrix work?"
REWRITE_PRIOR_ASSISTANT = "Use a GPU."
REWRITE_FOLLOW_UP = "Why is it faster?"
ANSWER_QUESTION = "What does a GPU accelerate?"
ANSWER_CONTEXT_ID = "C1"
ANSWER_CONTEXT_TEXT = "A GPU accelerates parallel math."
VERIFY_CLAIMS = ("A GPU accelerates parallel math.", "A GPU stores every document.")


def build_smoke_requests(catalog: ContractCatalog) -> dict[Role, RequestSpec]:
    return {
        "embed": build_embed_request(catalog.for_role("embed"), EMBED_TEXT),
        "rerank": build_rerank_request(catalog.for_role("rerank"), RERANK_QUERY, RERANK_PASSAGES),
        "rewrite": build_rewrite_request(
            catalog.for_role("rewrite"), REWRITE_PRIOR_USER, REWRITE_PRIOR_ASSISTANT, REWRITE_FOLLOW_UP
        ),
        "answer": build_answer_request(
            catalog.for_role("answer"), ANSWER_QUESTION, ANSWER_CONTEXT_ID, ANSWER_CONTEXT_TEXT
        ),
        "verify": build_verify_request(catalog.for_role("verify"), VERIFY_CLAIMS),
    }
