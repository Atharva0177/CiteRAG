# P0-T05 Multilingual Dataset and Metrics Implementation Plan Fragment

> **For agentic workers:** This fragment becomes Tasks 8–9 of the final plan. Execute the approved final plan inline with `superpowers:executing-plans`; do not execute this fragment before final-plan approval. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Freeze an exact synthetic English/Hindi/Marathi retrieval probe and implement deterministic dense ranking, source-mapped rerank outcomes, and hand-verifiable per-language metrics.

**Architecture:** Keep frozen labels outside candidate selection. Rank the complete mixed-language corpus with standard-library cosine similarity and stable-ID tie-breaking, slice dense top six without query/gold inputs, then map validated rerank indices back to those exact candidates. Compute dense, conditional rerank, and end-to-end metrics separately; absent gold remains an end-to-end miss and never gets injected.

**Tech Stack:** Python standard library (`dataclasses`, `json`, `math`, `pathlib`), pytest, UTF-8 LF JSONL, Conda `cv`.

## Global Constraints

- Execute only after Tasks 1–7 and final-plan approval; work inline in Conda `cv`.
- Exactly 18 passages: six each in English, Hindi, Marathi. Exactly 12 questions: four per language, each with one same-language gold passage.
- IDs `en-p02`/`en-p04`, `hi-p02`/`hi-p04`, and `mr-p02`/`mr-p04` are the two unqueried distractors per language.
- Structurally aligned public-service facts use different entities, values, and actions across languages; no passage is a duplicate translation of another gold answer.
- Freeze exact UTF-8 LF bytes before live execution. Any later text edit invalidates fixture hashes and requires renewed fixture review/live authorization.
- Dense ranking always covers all 18 passages, sorts by `(-score, passage_id)`, and selects six without labels. Gold is never inserted, boosted, or used to alter dense order.
- Rerank all six selected candidates once even when gold is absent. Preserve original candidate indices, passage IDs, ranks, and raw logits.
- Metrics remain per language; no pooled score replaces them. Conditional metrics use only gold-present queries and are `null` at zero denominator.
- Synthetic preliminary quality only: no statistical-significance, threshold, abstention, unanswerable, hybrid, top-30-to-top-8, P5, or owner-document-quality claim.
- No network, NumPy, SciPy, LLM judge, production retrieval changes, hosted calls, commits, pushes, PRs, or later-task integration.
- Coverage: SC-15, SC-19, SC-31, SC-32, SC-33, SC-34; limitation/report ownership supports SC-35 and SC-41.

---

### Task 8: Freeze and strictly load the exact multilingual corpus and questions

**Files:**
- Create: `tests/fixtures/nim/embed_rerank/corpus.jsonl`
- Create: `tests/fixtures/nim/embed_rerank/queries.jsonl`
- Create: `packages/eval/p0_multilingual.py`
- Create: `tests/test_p0_t05_multilingual.py`
- Modify: `.gitattributes`

**Interfaces:**
- Produces:

```python
Language = Literal["en", "hi", "mr"]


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


def load_corpus(path: Path) -> tuple[Passage, ...]: ...
def load_queries(path: Path) -> tuple[Query, ...]: ...
def validate_dataset(corpus: Sequence[Passage], queries: Sequence[Query]) -> None: ...
```

Loaders require exact keys, types, IDs, counts, language counts, UTF-8 LF bytes, and unique nonempty text. `validate_dataset` requires valid same-language gold references and exactly two unqueried passages per language.

- [ ] **Step 1: Author exact frozen corpus JSONL**

Create `tests/fixtures/nim/embed_rerank/corpus.jsonl` with exactly these 18 UTF-8 lines and a final LF:

```jsonl
{"passage_id": "en-p01", "language": "en", "text": "The Riverton library opens at 09:30 on Mondays and offers a quiet reading room on the second floor."}
{"passage_id": "en-p02", "language": "en", "text": "The Hillcrest library opens at 11:00 on Mondays and hosts a chess club in the basement."}
{"passage_id": "en-p03", "language": "en", "text": "The Blue Line ferry departs from North Pier at 14:15 on Saturdays and accepts bicycles without a reservation."}
{"passage_id": "en-p04", "language": "en", "text": "The Green Line ferry departs from East Pier at 16:45 on Saturdays and requires a bicycle reservation."}
{"passage_id": "en-p05", "language": "en", "text": "At Surya Clinic, Tuesday asthma appointments begin at 08:00, and patients should bring their previous prescription."}
{"passage_id": "en-p06", "language": "en", "text": "The Alder Museum allows free entry for students on Wednesdays after 15:00 when a valid student card is shown."}
{"passage_id": "hi-p01", "language": "hi", "text": "जयपुर का सार्वजनिक जल केंद्र रविवार को सुबह 7:45 बजे खुलता है और वहां नि:शुल्क पेयजल की बोतलें भरने की सुविधा है।"}
{"passage_id": "hi-p02", "language": "hi", "text": "उदयपुर का सार्वजनिक जल केंद्र रविवार को सुबह 9:15 बजे खुलता है और वहां केवल बीस लीटर तक पानी भरा जा सकता है।"}
{"passage_id": "hi-p03", "language": "hi", "text": "बस सेवा B-12 सोमवार से शुक्रवार तक स्टेशन चौक से शाम 6:20 बजे चलती है और विद्यार्थियों को किराए में 25 प्रतिशत की छूट देती है।"}
{"passage_id": "hi-p04", "language": "hi", "text": "बस सेवा C-08 सोमवार से शुक्रवार तक बाजार चौक से शाम 7:05 बजे चलती है और वरिष्ठ नागरिकों को किराए में 50 प्रतिशत की छूट देती है।"}
{"passage_id": "hi-p05", "language": "hi", "text": "मेहर पौधशाला में तुलसी के पौधे मंगलवार और शुक्रवार को दोपहर 3 बजे तक उपलब्ध रहते हैं और प्रति ग्राहक अधिकतम चार पौधे दिए जाते हैं।"}
{"passage_id": "hi-p06", "language": "hi", "text": "नगर निगम का ई-कचरा संग्रह केंद्र हर महीने के पहले शनिवार को पुरानी बैटरियाँ स्वीकार करता है, लेकिन टूटे टीवी स्वीकार नहीं करता।"}
{"passage_id": "mr-p01", "language": "mr", "text": "कोल्हापूरच्या समुदाय क्रीडा केंद्रात मंगळवारी सकाळी 6:30 वाजता योग वर्ग सुरू होतो आणि सहभागींनी स्वतःची योगपेटी आणायची असते."}
{"passage_id": "mr-p02", "language": "mr", "text": "साताऱ्याच्या समुदाय क्रीडा केंद्रात मंगळवारी सकाळी 7:45 वाजता कराटे वर्ग सुरू होतो आणि सहभागींनी पांढरा खेळाचा पोशाख घालायचा असतो."}
{"passage_id": "mr-p03", "language": "mr", "text": "गोदा नदीकाठीच्या सफाई मोहिमेसाठी शनिवारी दुपारी 2 वाजता पुलाजवळील नोंदणी केंद्रावर नोंदणी करावी लागते; दस्ताने संस्थेकडून दिले जातात."}
{"passage_id": "mr-p04", "language": "mr", "text": "गिरिणार वनस्पती उद्यानात रविवारी सकाळी 10 वाजता मार्गदर्शित सहल सुरू होते आणि प्रवेशासाठी आधार कार्ड आवश्यक असते."}
{"passage_id": "mr-p05", "language": "mr", "text": "श्रीराम अन्नछत्रात दर बुधवारी रात्री 8:30 वाजपर्यंत जेवण वाटप होते आणि प्रत्येक कुटुंबाला दोन पुनर्वापर डबे आणता येतात."}
{"passage_id": "mr-p06", "language": "mr", "text": "सारंगपुर ग्रंथालयात महिन्याच्या दुसऱ्या गुरुवारी संध्याकाळी 5 वाजता मुलांच्या कथावाचनाचा कार्यक्रम होतो आणि नोंदणी मोफत असते."}
```

The paired Jaipur/Udaipur, B-12/C-08, and Kolhapur/Satara facts are near misses with changed entities, times, or actions. English has analogous Riverton/Hillcrest and Blue/Green ferry near misses. Other passages add distinct queried and unqueried public-service facts.

- [ ] **Step 2: Author exact frozen query JSONL and preserve fixture bytes**

Create `tests/fixtures/nim/embed_rerank/queries.jsonl` with exactly these 12 UTF-8 lines and a final LF:

```jsonl
{"query_id": "en-q01", "language": "en", "text": "What time does the Riverton library open on Mondays?", "gold_passage_id": "en-p01"}
{"query_id": "en-q02", "language": "en", "text": "When does the Blue Line ferry leave North Pier on Saturdays?", "gold_passage_id": "en-p03"}
{"query_id": "en-q03", "language": "en", "text": "What should patients bring to Tuesday asthma appointments at Surya Clinic?", "gold_passage_id": "en-p05"}
{"query_id": "en-q04", "language": "en", "text": "On which day can students enter the Alder Museum free after 15:00?", "gold_passage_id": "en-p06"}
{"query_id": "hi-q01", "language": "hi", "text": "जयपुर का सार्वजनिक जल केंद्र रविवार को कितने बजे खुलता है?", "gold_passage_id": "hi-p01"}
{"query_id": "hi-q02", "language": "hi", "text": "बस सेवा B-12 में विद्यार्थियों को किराए में कितनी छूट मिलती है?", "gold_passage_id": "hi-p03"}
{"query_id": "hi-q03", "language": "hi", "text": "मेहर पौधशाला में एक ग्राहक अधिकतम कितने तुलसी के पौधे ले सकता है?", "gold_passage_id": "hi-p05"}
{"query_id": "hi-q04", "language": "hi", "text": "नगर निगम का ई-कचरा केंद्र कौन सी वस्तुएँ स्वीकार करता है और कौन सी नहीं?", "gold_passage_id": "hi-p06"}
{"query_id": "mr-q01", "language": "mr", "text": "कोल्हापूरच्या समुदाय क्रीडा केंद्रातील योग वर्गासाठी सहभागींनी काय आणायचे असते?", "gold_passage_id": "mr-p01"}
{"query_id": "mr-q02", "language": "mr", "text": "गोदा नदीकाठीच्या सफाई मोहिमेसाठी शनिवारी किती वाजता नोंदणी करावी लागते?", "gold_passage_id": "mr-p03"}
{"query_id": "mr-q03", "language": "mr", "text": "श्रीराम अन्नछत्रात बुधवारी रात्री किती वाजेपर्यंत जेवण वाटप होते?", "gold_passage_id": "mr-p05"}
{"query_id": "mr-q04", "language": "mr", "text": "सारंगपुर ग्रंथालयात मुलांच्या कथावाचनाचा कार्यक्रम कोणत्या वारी होतो?", "gold_passage_id": "mr-p06"}
```

Append to `.gitattributes` before these files are staged:

```gitattributes
tests/fixtures/nim/embed_rerank/*.jsonl -text whitespace=cr-at-eol,-blank-at-eof
```

- [ ] **Step 3: Write failing frozen-dataset and loader tests**

Create `tests/test_p0_t05_multilingual.py`:

```python
from collections import Counter
from dataclasses import replace
from pathlib import Path

import pytest

from packages.eval.p0_multilingual import (
    load_corpus,
    load_queries,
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
```

- [ ] **Step 4: Run dataset tests to verify RED**

Run:

```bash
conda run -n cv python -m pytest -q tests/test_p0_t05_multilingual.py
```

Expected: collection fails because `packages/eval/p0_multilingual.py` does not exist. Fixture files already exist, so failure isolates missing loader implementation.

- [ ] **Step 5: Implement strict JSONL records, loaders, and dataset invariants**

Create `packages/eval/p0_multilingual.py`:

```python
import json
from collections import Counter
from collections.abc import Sequence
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
    if len({item.gold_passage_id for item in queries}) != len(queries):
        raise ValueError("Each query must own a distinct gold passage")

    for query in queries:
        if query.gold_passage_id not in passages:
            raise ValueError(f"Query {query.query_id} references unknown gold passage")
        if passages[query.gold_passage_id].language != query.language:
            raise ValueError("Every query must have a same-language gold passage")
    queried = {query.gold_passage_id for query in queries}
    for language in LANGUAGES:
        unqueried = {
            item.passage_id for item in corpus if item.language == language and item.passage_id not in queried
        }
        if len(unqueried) != 2:
            raise ValueError(f"Language {language} must have exactly two unqueried distractors")
```

`Any` is used by the strict JSON parser. Task 9 adds `math` and `Mapping` only when their consumers are implemented, keeping the Task 8 lint gate clean.

- [ ] **Step 6: Run dataset tests and lint to verify GREEN**

Run:

```bash
conda run -n cv python -m pytest -q tests/test_p0_t05_multilingual.py
conda run -n cv python -m ruff check packages/eval/p0_multilingual.py tests/test_p0_t05_multilingual.py
```

Expected: three tests pass with zero failures; Ruff reports no errors. No tokenizer or model package is imported.

- [ ] **Step 7: Freeze hashes and inspect exact dataset scope**

Run:

```bash
C:/Users/manda/miniconda3/envs/cv/python.exe -c 'from pathlib import Path; import hashlib; paths=[Path("tests/fixtures/nim/embed_rerank/corpus.jsonl"),Path("tests/fixtures/nim/embed_rerank/queries.jsonl")]; [print(hashlib.sha256(p.read_bytes()).hexdigest(),p) for p in paths]'
git check-attr text whitespace -- tests/fixtures/nim/embed_rerank/corpus.jsonl tests/fixtures/nim/embed_rerank/queries.jsonl
git diff --check
git diff -- .gitattributes tests/fixtures/nim/embed_rerank/corpus.jsonl tests/fixtures/nim/embed_rerank/queries.jsonl packages/eval/p0_multilingual.py tests/test_p0_t05_multilingual.py
```

Expected: two stable SHA-256 values; both JSONL paths show `-text`; diff contains only the exact text above and scoped code/tests. Step 7 fixture generation and Step 10 live authorization must reuse these bytes and record multilingual review/limitations. Do not edit text to improve metric results after seeing live outcomes.

---

### Task 9: Implement deterministic dense ranking, source-mapped outcomes, and per-language metrics

**Files:**
- Modify: `packages/eval/p0_multilingual.py`
- Modify: `tests/test_p0_t05_multilingual.py`

**Interfaces:**
- Consumes: frozen `Passage`, `Query`, `DenseCandidate`; validated rerank entries with exact `index` and finite `logit` fields.
- Produces:

```python
def cosine(left: Sequence[float], right: Sequence[float]) -> float: ...


def rank_passages(
    query_vector: Sequence[float],
    passages: Sequence[Passage],
    passage_vectors: Mapping[str, Sequence[float]],
) -> list[DenseCandidate]: ...


def select_dense_candidates(
    ranking: Sequence[DenseCandidate], *, limit: int = 6
) -> list[DenseCandidate]: ...


def build_query_outcome(
    query: Query,
    full_ranking: Sequence[DenseCandidate],
    rerankings: Sequence[Mapping[str, Any]],
) -> dict[str, Any]: ...


def summarize_language(
    outcomes: Sequence[Mapping[str, Any]], language: Language
) -> dict[str, Any]: ...


def summarize_all_languages(
    outcomes: Sequence[Mapping[str, Any]],
) -> dict[str, dict[str, Any]]: ...
```

- [ ] **Step 1: Add failing cosine, exact-tie, mixed-corpus, and gold-free selection tests**

Merge `DenseCandidate`, `Passage`, `Query`, `cosine`, `rank_passages`, and
`select_dense_candidates` into the existing `packages.eval.p0_multilingual` import, preserving isort and
avoiding duplicate names, then append:

```python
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
```

`build_query_outcome` is intentionally imported in Step 2 before this test can pass; Step 1 therefore also establishes RED for missing outcome behavior.

- [ ] **Step 2: Add failing source-mapping and outcome tests**

Add `build_query_outcome` to the module import, then append:

```python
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
```

- [ ] **Step 3: Run ranking/outcome tests to verify RED**

Run:

```bash
conda run -n cv python -m pytest -q tests/test_p0_t05_multilingual.py
```

Expected: collection fails because `cosine`, `rank_passages`, `select_dense_candidates`, and `build_query_outcome` are missing. Dataset tests remain unchanged.

- [ ] **Step 4: Implement cosine, full-corpus ranking, gold-free slicing, and outcome mapping**

Add `import math` after `import json` and change `from collections.abc import Sequence` to `from collections.abc import Mapping, Sequence`. Then append to `packages/eval/p0_multilingual.py`:

```python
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
```

- [ ] **Step 5: Run ranking/outcome tests to verify GREEN**

Run:

```bash
conda run -n cv python -m pytest -q tests/test_p0_t05_multilingual.py
conda run -n cv python -m ruff check packages/eval/p0_multilingual.py tests/test_p0_t05_multilingual.py
```

Expected: all current tests pass with zero failures; Ruff reports no errors. Relabeled gold changes labels only, never dense candidates or reranked source mapping.

- [ ] **Step 6: Add hand-calculated metric and zero-denominator tests**

Add `summarize_all_languages` and `summarize_language` to the module import, then append:

```python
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
```

- [ ] **Step 7: Implement exact per-language metric formulas**

Append:

```python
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
```

Dense MRR uses full-corpus rank. Conditional MRR excludes absent gold; end-to-end MRR includes it as zero. No probability or threshold transformation is applied to raw logits.

- [ ] **Step 8: Run complete multilingual, regression, and dependency checks**

Run:

```bash
conda run -n cv python -m pytest -q tests/test_p0_t05_multilingual.py
conda run -n cv python -m ruff check packages/eval/p0_multilingual.py tests/test_p0_t05_multilingual.py
conda run -n cv python -m pytest -q tests/test_p0_t05_capabilities.py tests/test_p0_t05_tokenizer.py
conda run -n cv python -m pytest -q tests/test_nim_roles.py tests/test_nim_transport.py
git diff --check
```

Expected: all tests pass with zero failures; Ruff reports no errors. Hand-calculated values remain exactly `0.46875` dense MRR and `0.625` end-to-end MRR; zero conditional denominator remains `null`.

- [ ] **Step 9: Audit standard-library boundary and frozen-file hashes**

Run:

```bash
C:/Users/manda/miniconda3/envs/cv/python.exe -c 'import ast; from pathlib import Path; tree=ast.parse(Path("packages/eval/p0_multilingual.py").read_text(encoding="utf-8")); names={name.split(".")[0] for node in ast.walk(tree) if isinstance(node,(ast.Import,ast.ImportFrom)) for name in ([node.module] if isinstance(node,ast.ImportFrom) else [item.name for item in node.names])}; assert names <= {"json","math","collections","dataclasses","pathlib","typing","__future__"},names; print("PASS: standard-library-only imports",sorted(names))'
C:/Users/manda/miniconda3/envs/cv/python.exe -c 'from pathlib import Path; import hashlib; paths=[Path("tests/fixtures/nim/embed_rerank/corpus.jsonl"),Path("tests/fixtures/nim/embed_rerank/queries.jsonl")]; [print(hashlib.sha256(p.read_bytes()).hexdigest(),p) for p in paths]'
git diff --check
git status --short
```

Expected: import audit passes; hashes match Step 7 exactly; only scoped plan-approved files change. Any hash drift stops later fixture generation/live authorization until text and tests are reviewed again.

## Fragment verification checklist

- Exact text above satisfies SC-19 counts and SC-31 structural alignment/near misses; human multilingual review remains a live-authorization gate.
- Standard-library cosine, full mixed-corpus ranking, stable-ID ties, label-free selection, and complete source mapping satisfy SC-15 and SC-32.
- Exact per-query fields, six reranked records even without gold, and explicit three-way outcomes satisfy SC-33.
- Hand-calculated dense/conditional/end-to-end formulas and zero-denominator behavior satisfy SC-34 without a pooled replacement.
- No quality threshold, cross-lingual claim, significance claim, or P5 substitution is introduced; Step 9 reports retain SC-35 limitations.
- Fixture LF attributes and repeated hashes protect deterministic replay and cross-platform evidence.
- No fixture response generation, serial executor, CLI, evidence writer, live call, commit, push, or downstream task is introduced here.
