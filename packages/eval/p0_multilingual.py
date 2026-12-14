import json
import math
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, cast

Language = Literal["en", "hi", "mr"]
LANGUAGES: tuple[Language, ...] = ("en", "hi", "mr")
EXPECTED_PASSAGE_IDS = tuple(f"{language}-p{number:02d}" for language in LANGUAGES for number in range(1, 7))
EXPECTED_QUERY_IDS = tuple(f"{language}-q{number:02d}" for language in LANGUAGES for number in range(1, 5))


@dataclass(frozen=True)
class Passage:
    passage_id: str
    language: Language
    text: str


@dataclass(frozen=True)
class Query:
    query_id: str
    language: Language
    text: str
    gold_passage_id: str


@dataclass(frozen=True)
class DenseCandidate:
    passage_id: str
    score: float
    rank: int


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def _reject_constant(value: str) -> None:
    raise ValueError(f"Non-finite JSON constant is not allowed: {value}")


def _jsonl(path: Path, fields: set[str]) -> list[dict[str, str]]:
    raw = Path(path).read_bytes()
    if raw.startswith(b"\xef\xbb\xbf"):
        raise ValueError("JSONL must not contain a UTF-8 BOM")
    if b"\r" in raw or not raw.endswith(b"\n"):
        raise ValueError("JSONL must use exact UTF-8 LF bytes with a final LF")
    lines = raw.decode("utf-8").splitlines()
    if not lines or any(not line.strip() for line in lines):
        raise ValueError("JSONL must contain only nonempty records")

    records = []
    for line in lines:
        value = json.loads(line, object_pairs_hook=_unique_object, parse_constant=_reject_constant)
        if not isinstance(value, dict) or set(value) != fields:
            raise ValueError(f"JSONL record must have exactly {sorted(fields)}")
        if any(type(item) is not str or not item.strip() for item in value.values()):
            raise ValueError("JSONL fields must be nonempty strings")
        records.append(value)
    return records


def load_corpus(path: Path) -> tuple[Passage, ...]:
    records = _jsonl(path, {"passage_id", "language", "text"})
    corpus = tuple(
        Passage(
            passage_id=record["passage_id"],
            language=cast(Language, record["language"]),
            text=record["text"],
        )
        for record in records
    )
    if tuple(item.passage_id for item in corpus) != EXPECTED_PASSAGE_IDS:
        raise ValueError("Corpus IDs or order differ from the frozen 18-passage contract")
    if Counter(item.language for item in corpus) != Counter({language: 6 for language in LANGUAGES}):
        raise ValueError("Corpus language counts must be six per language")
    if any(item.language not in LANGUAGES for item in corpus):
        raise ValueError("Corpus language must be en, hi, or mr")
    if len({item.text for item in corpus}) != len(corpus):
        raise ValueError("Corpus text must be unique")
    return corpus


def load_queries(path: Path) -> tuple[Query, ...]:
    records = _jsonl(path, {"query_id", "language", "text", "gold_passage_id"})
    queries = tuple(
        Query(
            query_id=record["query_id"],
            language=cast(Language, record["language"]),
            text=record["text"],
            gold_passage_id=record["gold_passage_id"],
        )
        for record in records
    )
    if tuple(item.query_id for item in queries) != EXPECTED_QUERY_IDS:
        raise ValueError("Query IDs or order differ from the frozen 12-query contract")
    if any(item.language not in LANGUAGES for item in queries):
        raise ValueError("Query language must be en, hi, or mr")
    if Counter(item.language for item in queries) != Counter({language: 4 for language in LANGUAGES}):
        raise ValueError("Query language counts must be four per language")
    if len({item.text for item in queries}) != len(queries):
        raise ValueError("Query text must be unique")
    return queries


def validate_dataset(corpus: Sequence[Passage], queries: Sequence[Query]) -> None:
    passages = {item.passage_id: item for item in corpus}
    if len(passages) != len(corpus):
        raise ValueError("Passage IDs must be unique")
    if len({item.query_id for item in queries}) != len(queries):
        raise ValueError("Query IDs must be unique")

    for query in queries:
        if query.gold_passage_id not in passages:
            raise ValueError(f"Query {query.query_id} references unknown gold passage")
        if passages[query.gold_passage_id].language != query.language:
            raise ValueError("Every query must have a same-language gold passage")
    if len({item.gold_passage_id for item in queries}) != len(queries):
        raise ValueError("Each query must own a distinct gold passage")

    queried = {query.gold_passage_id for query in queries}
    for language in LANGUAGES:
        unqueried = {
            item.passage_id for item in corpus if item.language == language and item.passage_id not in queried
        }
        if len(unqueried) != 2:
            raise ValueError(f"Language {language} must have exactly two unqueried distractors")


def _vector(values: Sequence[float]) -> tuple[float, ...]:
    if isinstance(values, (str, bytes)) or not values:
        raise ValueError("Vectors must have the same nonempty dimension")
    result = []
    for value in values:
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise ValueError("Vector components must be finite numbers")
        result.append(float(value))
    return tuple(result)


def cosine(left: Sequence[float], right: Sequence[float]) -> float:
    left_values = _vector(left)
    right_values = _vector(right)
    if len(left_values) != len(right_values):
        raise ValueError("Vectors must have the same nonempty dimension")
    left_norm = math.fsum(value * value for value in left_values)
    right_norm = math.fsum(value * value for value in right_values)
    if left_norm == 0.0 or right_norm == 0.0:
        raise ValueError("Cosine similarity is undefined for a zero norm vector")
    value = math.fsum(a * b for a, b in zip(left_values, right_values)) / math.sqrt(left_norm * right_norm)
    return max(-1.0, min(1.0, value))


def rank_passages(
    query_vector: Sequence[float],
    passages: Sequence[Passage],
    passage_vectors: Mapping[str, Sequence[float]],
) -> list[DenseCandidate]:
    passage_ids = [item.passage_id for item in passages]
    if not passage_ids or len(set(passage_ids)) != len(passage_ids):
        raise ValueError("Dense ranking requires unique passage IDs")
    if set(passage_vectors) != set(passage_ids):
        raise ValueError("Passage vectors must cover exactly the complete mixed corpus")
    scored = [
        DenseCandidate(item.passage_id, cosine(query_vector, passage_vectors[item.passage_id]), 0)
        for item in passages
    ]
    scored.sort(key=lambda item: (-item.score, item.passage_id))
    return [DenseCandidate(item.passage_id, item.score, rank) for rank, item in enumerate(scored, 1)]


def select_dense_candidates(
    ranking: Sequence[DenseCandidate], *, limit: int = 6
) -> list[DenseCandidate]:
    if type(limit) is not int or limit < 1:
        raise ValueError("Dense candidate limit must be a positive integer")
    return list(ranking[:limit])


def _checked_full_ranking(ranking: Sequence[DenseCandidate]) -> list[DenseCandidate]:
    if not ranking:
        raise ValueError("Full dense ranking must not be empty")
    result = list(ranking)
    if len({item.passage_id for item in result}) != len(result):
        raise ValueError("Full dense ranking passage IDs must be unique")
    for rank, item in enumerate(result, 1):
        if item.rank != rank or not math.isfinite(item.score):
            raise ValueError("Full dense ranking must have finite scores and contiguous ranks")
        if rank > 1:
            previous = result[rank - 2]
            if previous.score < item.score:
                raise ValueError("Full dense ranking must use descending scores")
            if previous.score == item.score and previous.passage_id > item.passage_id:
                raise ValueError("Full dense ranking must break exact ties by passage ID")
    return result


def _mapped_rerankings(
    candidates: Sequence[DenseCandidate], rerankings: Sequence[Mapping[str, Any]]
) -> list[dict[str, Any]]:
    if len(rerankings) != len(candidates) or not candidates:
        raise ValueError("Rerank results must cover every candidate exactly once")
    mapped = []
    seen = set()
    previous_logit = None
    for rank, entry in enumerate(rerankings, 1):
        if not isinstance(entry, Mapping) or set(entry) != {"index", "logit"}:
            raise ValueError("Rerank entries must contain exactly index and logit")
        index = entry["index"]
        logit = entry["logit"]
        if type(index) is not int or index not in range(len(candidates)) or index in seen:
            raise ValueError("Rerank results must cover every candidate exactly once")
        if isinstance(logit, bool) or not isinstance(logit, (int, float)) or not math.isfinite(logit):
            raise ValueError("Rerank logits must be finite numbers")
        if previous_logit is not None and previous_logit < logit:
            raise ValueError("Rerank results must use descending logit order")
        seen.add(index)
        previous_logit = logit
        mapped.append(
            {
                "rank": rank,
                "passage_id": candidates[index].passage_id,
                "original_candidate_index": index,
                "logit": float(logit),
            }
        )
    if seen != set(range(len(candidates))):
        raise ValueError("Rerank results must cover every candidate exactly once")
    return mapped


def build_query_outcome(
    query: Query,
    full_ranking: Sequence[DenseCandidate],
    rerankings: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    ranking = _checked_full_ranking(full_ranking)
    candidates = select_dense_candidates(ranking)
    by_id = {item.passage_id: item for item in ranking}
    if query.gold_passage_id not in by_id:
        raise ValueError("Gold passage is absent from the full dense ranking")
    dense_full_gold_rank = by_id[query.gold_passage_id].rank
    gold_candidate_present = dense_full_gold_rank <= len(candidates)
    reranked = _mapped_rerankings(candidates, rerankings)
    rerank_gold_rank = next(
        (item["rank"] for item in reranked if item["passage_id"] == query.gold_passage_id), None
    )
    if not gold_candidate_present:
        outcome = "gold_not_retrieved"
    elif rerank_gold_rank == 1:
        outcome = "correct"
    else:
        outcome = "incorrect"
    return {
        "query_id": query.query_id,
        "language": query.language,
        "text": query.text,
        "gold_passage_id": query.gold_passage_id,
        "dense_gold_rank": dense_full_gold_rank if gold_candidate_present else None,
        "dense_full_gold_rank": dense_full_gold_rank,
        "dense_top_six": [
            {"rank": item.rank, "passage_id": item.passage_id, "score": item.score} for item in candidates
        ],
        "gold_candidate_present": gold_candidate_present,
        "reranked": reranked,
        "rerank_gold_rank": rerank_gold_rank,
        "outcome": outcome,
    }


def _metric_values(outcome: Mapping[str, Any]) -> tuple[int, bool, float, bool]:
    full_rank = outcome.get("dense_full_gold_rank")
    if type(full_rank) is not int or full_rank < 1:
        raise ValueError("dense_full_gold_rank must be a positive integer")
    present = outcome.get("gold_candidate_present")
    if type(present) is not bool or present != (full_rank <= 6):
        raise ValueError("Gold candidate presence must match dense full-corpus rank")
    dense_gold_rank = outcome.get("dense_gold_rank")
    if dense_gold_rank != (full_rank if present else None):
        raise ValueError("dense_gold_rank must be null outside dense top six")
    rerank_rank = outcome.get("rerank_gold_rank")
    if present and (type(rerank_rank) is not int or rerank_rank < 1):
        raise ValueError("Gold-present outcomes require a positive rerank rank")
    if not present and rerank_rank is not None:
        raise ValueError("Absent gold must have null rerank rank")
    expected = "gold_not_retrieved" if not present else "correct" if rerank_rank == 1 else "incorrect"
    if outcome.get("outcome") != expected:
        raise ValueError("Outcome label is inconsistent with candidate/rerank observations")
    reciprocal_rerank = 1.0 / rerank_rank if present else 0.0
    return full_rank, present, reciprocal_rerank, rerank_rank == 1 if present else False


def summarize_language(
    outcomes: Sequence[Mapping[str, Any]], language: Language
) -> dict[str, Any]:
    if language not in LANGUAGES:
        raise ValueError("Language must be en, hi, or mr")
    selected = [outcome for outcome in outcomes if outcome.get("language") == language]
    if not selected:
        raise ValueError(f"No outcomes for language {language}")
    values = [_metric_values(outcome) for outcome in selected]
    n = len(values)
    conditional = [value for value in values if value[1]]
    conditional_n = len(conditional)
    return {
        "n": n,
        "dense_recall_at_1": sum(value[0] <= 1 for value in values) / n,
        "dense_recall_at_3": sum(value[0] <= 3 for value in values) / n,
        "dense_recall_at_6": sum(value[0] <= 6 for value in values) / n,
        "dense_mrr": math.fsum(1.0 / value[0] for value in values) / n,
        "gold_candidate_coverage": sum(value[1] for value in values) / n,
        "conditional_rerank_n": conditional_n,
        "conditional_rerank_top1_accuracy": (
            sum(value[3] for value in conditional) / conditional_n if conditional_n else None
        ),
        "conditional_rerank_mrr": (
            math.fsum(value[2] for value in conditional) / conditional_n if conditional_n else None
        ),
        "end_to_end_recall_at_1": sum(value[3] for value in values) / n,
        "end_to_end_mrr": math.fsum(value[2] for value in values) / n,
    }


def summarize_all_languages(
    outcomes: Sequence[Mapping[str, Any]],
) -> dict[str, dict[str, Any]]:
    if len({outcome.get("query_id") for outcome in outcomes}) != len(outcomes):
        raise ValueError("Outcome query IDs must be unique")
    for language in LANGUAGES:
        count = sum(outcome.get("language") == language for outcome in outcomes)
        if count != 4:
            raise ValueError(f"Language {language} must have exactly four queries")
    if len(outcomes) != 12:
        raise ValueError("Multilingual summary requires exactly 12 outcomes")
    return {language: summarize_language(outcomes, language) for language in LANGUAGES}
