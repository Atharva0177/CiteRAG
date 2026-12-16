from collections import Counter
from dataclasses import replace
from pathlib import Path

import pytest

from packages.eval.p0_multilingual import (
    DenseCandidate,
    Passage,
    Query,
    build_query_outcome,
    cosine,
    load_corpus,
    load_queries,
    rank_passages,
    select_dense_candidates,
    summarize_all_languages,
    summarize_language,
    validate_dataset,
)

FIXTURES = Path(__file__).parent / "fixtures" / "nim" / "embed_rerank"


def _dataset():
    corpus = load_corpus(FIXTURES / "corpus.jsonl")
    queries = load_queries(FIXTURES / "queries.jsonl")
    validate_dataset(corpus, queries)
    return corpus, queries


def test_frozen_dataset_has_exact_counts_golds_and_unqueried_distractors():
    corpus, queries = _dataset()

    assert len(corpus) == 18
    assert len(queries) == 12
    assert Counter(item.language for item in corpus) == {"en": 6, "hi": 6, "mr": 6}
    assert Counter(item.language for item in queries) == {"en": 4, "hi": 4, "mr": 4}
    assert len({item.text for item in corpus}) == 18
    assert len({item.text for item in queries}) == 12
    assert len({item.gold_passage_id for item in queries}) == 12

    passages = {item.passage_id: item for item in corpus}
    assert all(passages[query.gold_passage_id].language == query.language for query in queries)
    queried = {query.gold_passage_id for query in queries}
    assert {item.passage_id for item in corpus if item.passage_id not in queried} == {
        "en-p02", "en-p04", "hi-p02", "hi-p04", "mr-p02", "mr-p04"
    }


def test_loaders_reject_language_drift_and_crlf_bytes(tmp_path):
    source = (FIXTURES / "corpus.jsonl").read_bytes()
    bad_language = tmp_path / "bad-language.jsonl"
    bad_language.write_bytes(source.replace(b'"language": "en"', b'"language": "xx"', 1))
    with pytest.raises(ValueError, match="language"):
        load_corpus(bad_language)

    crlf = tmp_path / "crlf.jsonl"
    crlf.write_bytes(source.replace(b"\n", b"\r\n"))
    with pytest.raises(ValueError, match="LF"):
        load_corpus(crlf)


def test_dataset_validation_rejects_missing_or_cross_language_gold():
    corpus, queries = _dataset()

    missing = list(queries)
    missing[0] = replace(missing[0], gold_passage_id="en-missing")
    with pytest.raises(ValueError, match="unknown gold"):
        validate_dataset(corpus, missing)

    cross_language = list(queries)
    cross_language[0] = replace(cross_language[0], gold_passage_id="hi-p01")
    with pytest.raises(ValueError, match="same-language"):
        validate_dataset(corpus, cross_language)


def test_cosine_is_finite_and_rejects_zero_or_mismatched_vectors():
    assert cosine([1.0, 0.0], [1.0, 0.0]) == pytest.approx(1.0)
    assert cosine([1.0, 0.0], [0.0, 1.0]) == pytest.approx(0.0)
    with pytest.raises(ValueError, match="zero norm"):
        cosine([0.0, 0.0], [1.0, 0.0])
    with pytest.raises(ValueError, match="same nonempty dimension"):
        cosine([1.0], [1.0, 0.0])
    with pytest.raises(ValueError, match="finite"):
        cosine([float("nan"), 0.0], [1.0, 0.0])


def test_dense_ranking_uses_full_mixed_corpus_and_stable_id_ties():
    passages = [
        Passage("p-b", "en", "b"),
        Passage("p-a", "hi", "a"),
        Passage("p-c", "mr", "c"),
    ]
    vectors = {"p-b": [1.0, 0.0], "p-a": [1.0, 0.0], "p-c": [0.0, 1.0]}

    ranking = rank_passages([1.0, 0.0], passages, vectors)

    assert [(item.passage_id, item.rank) for item in ranking] == [("p-a", 1), ("p-b", 2), ("p-c", 3)]
    assert [item.passage_id for item in select_dense_candidates(ranking, limit=2)] == ["p-a", "p-b"]


def test_candidate_selection_is_invariant_to_gold_relabeling():
    passages = [Passage(f"p-{index}", "en", str(index)) for index in range(8)]
    vectors = {item.passage_id: [float(8 - index), 1.0] for index, item in enumerate(passages)}
    ranking = rank_passages([1.0, 0.0], passages, vectors)

    selected = select_dense_candidates(ranking)
    first = build_query_outcome(
        Query("q", "en", "question", "p-0"), ranking, [{"index": i, "logit": float(6 - i)} for i in range(6)]
    )
    relabeled = build_query_outcome(
        Query("q", "en", "question", "p-7"), ranking, [{"index": i, "logit": float(6 - i)} for i in range(6)]
    )

    assert [item.passage_id for item in selected] == [f"p-{index}" for index in range(6)]
    assert first["dense_top_six"] == relabeled["dense_top_six"]
    assert first["reranked"] == relabeled["reranked"]
    assert first["gold_candidate_present"] is True
    assert relabeled["gold_candidate_present"] is False


def _ranking(count=7):
    return [DenseCandidate(f"p-{index}", float(count - index), index + 1) for index in range(count)]


def _rerankings(count=6):
    return [{"index": index, "logit": float(count - index)} for index in range(count)]


def test_outcome_maps_rerank_indices_to_dense_candidates_without_gold_injection():
    query = Query("en-q01", "en", "question", "p-0")
    rerankings = [{"index": 2, "logit": 9.0}, {"index": 0, "logit": 8.0}] + [
        {"index": index, "logit": float(6 - index)} for index in (1, 3, 4, 5)
    ]

    outcome = build_query_outcome(query, _ranking(), rerankings)

    assert outcome["dense_gold_rank"] == 1
    assert outcome["dense_full_gold_rank"] == 1
    assert outcome["gold_candidate_present"] is True
    assert outcome["reranked"][0] == {
        "rank": 1, "passage_id": "p-2", "original_candidate_index": 2, "logit": 9.0
    }
    assert outcome["rerank_gold_rank"] == 2
    assert outcome["outcome"] == "incorrect"
    assert set(outcome) == {
        "query_id", "language", "text", "gold_passage_id", "dense_gold_rank",
        "dense_full_gold_rank", "dense_top_six", "gold_candidate_present", "reranked",
        "rerank_gold_rank", "outcome",
    }


def test_absent_gold_still_reranks_six_and_is_end_to_end_miss():
    outcome = build_query_outcome(
        Query("en-q02", "en", "question", "p-6"), _ranking(), _rerankings()
    )

    assert outcome["dense_full_gold_rank"] == 7
    assert outcome["dense_gold_rank"] is None
    assert outcome["gold_candidate_present"] is False
    assert len(outcome["reranked"]) == 6
    assert outcome["rerank_gold_rank"] is None
    assert outcome["outcome"] == "gold_not_retrieved"


def test_outcome_rejects_incomplete_duplicate_or_ascending_rerank_results():
    query = Query("en-q01", "en", "question", "p-0")
    with pytest.raises(ValueError, match="cover every candidate"):
        build_query_outcome(query, _ranking(), _rerankings()[:-1])
    with pytest.raises(ValueError, match="descending"):
        build_query_outcome(query, _ranking(), list(reversed(_rerankings())))


def _metric_outcome(query_id, language, full_rank, rerank_rank):
    present = full_rank <= 6
    return {
        "query_id": query_id,
        "language": language,
        "dense_gold_rank": full_rank if present else None,
        "dense_full_gold_rank": full_rank,
        "gold_candidate_present": present,
        "rerank_gold_rank": rerank_rank if present else None,
        "outcome": "correct" if rerank_rank == 1 and present else "incorrect" if present else "gold_not_retrieved",
    }


def test_language_metrics_match_hand_calculation_including_absent_gold():
    outcomes = [
        _metric_outcome("en-q01", "en", 1, 1),
        _metric_outcome("en-q02", "en", 4, 2),
        _metric_outcome("en-q03", "en", 8, None),
        _metric_outcome("en-q04", "en", 2, 1),
    ]

    summary = summarize_language(outcomes, "en")

    assert summary == {
        "n": 4,
        "dense_recall_at_1": 0.25,
        "dense_recall_at_3": 0.5,
        "dense_recall_at_6": 0.75,
        "dense_mrr": 0.46875,
        "gold_candidate_coverage": 0.75,
        "conditional_rerank_n": 3,
        "conditional_rerank_top1_accuracy": pytest.approx(2 / 3),
        "conditional_rerank_mrr": pytest.approx(5 / 6),
        "end_to_end_recall_at_1": 0.5,
        "end_to_end_mrr": 0.625,
    }


def test_zero_conditional_denominator_is_null_and_all_languages_require_four():
    outcomes = [
        _metric_outcome(f"{language}-q{number:02d}", language, 6 + number, None)
        for language in ("en", "hi", "mr")
        for number in range(1, 5)
    ]

    summaries = summarize_all_languages(outcomes)

    assert set(summaries) == {"en", "hi", "mr"}
    for summary in summaries.values():
        assert summary["n"] == 4
        assert summary["dense_recall_at_6"] == 0.0
        assert summary["gold_candidate_coverage"] == 0.0
        assert summary["conditional_rerank_n"] == 0
        assert summary["conditional_rerank_top1_accuracy"] is None
        assert summary["conditional_rerank_mrr"] is None
        assert summary["end_to_end_recall_at_1"] == 0.0
        assert summary["end_to_end_mrr"] == 0.0

    with pytest.raises(ValueError, match="four queries"):
        summarize_all_languages(outcomes[:-1])
