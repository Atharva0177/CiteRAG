# P3-T05 Abstention Config Audit — threshold explicitly unset pending P5

Audit run against the real `config/retrieval.yaml` and real `apps/api` loaders
(offline script, zero hosted calls). D-P5-01 remains **open**.

## 1. Production config state

```text
raw key present: True            # retrieval.abstention_threshold exists — explicit, not absent-by-accident
raw value: None                  # explicitly unset
frozen value: None               # FrozenRetrieval.abstention_threshold is None
```

With the real (unset) production config, the gate evaluates as:

```text
{'answerable': True, 'reason': 'gate_disabled_uninitialized', 'top_score': -4.1,
 'threshold': None, 'threshold_version': 'uncalibrated', 'gate_enabled': False}
```

No guessed production threshold ships: while unset, no threshold-based refusal
can fire (D-P5-01, FR-RET-5 "calibrated in P5, not guessed").

## 2. Loader guard (D-P5-01 safety)

`load_retrieval` rejects any non-null threshold that is not a finite number:

```text
reject 'abc': yes (abstention_threshold must be null or a finite number (D-P5-01))
reject nan:   yes (abstention_threshold must be null or a finite number (D-P5-01))
reject inf:   yes (abstention_threshold must be null or a finite number (D-P5-01))
reject True:  yes (abstention_threshold must be null or a finite number (D-P5-01))
```

Bools are rejected explicitly (`isinstance(True, int)` would otherwise pass), and
`math.isfinite` blocks NaN/inf — a malformed threshold fails closed at config load,
never at answer time.

## 3. Version honesty

- Unset decisions carry version `uncalibrated` (constant `ABSTENTION_UNCALIBRATED`).
- Test fixtures use `synthetic-fixture-not-calibrated` — synthetic thresholds are
  labeled as such everywhere they appear; no fixture value is ever written to the
  production config.
- `calibration_trace` keeps `answerability_label: None` until P5 joins labeled
  gold-set data; P0 score-range probes (route facts, D-P0-05) are never used as a
  threshold source.

## 4. What P5-T03 must supply to resolve D-P5-01

Per the register (DECISION.md D-P5-01 "Required to resolve"): labeled calibration
data, the P0 score-scale contract, a threshold selection-curve report, and the
resulting retrieval/refusal/answer metrics with config hash and git SHA — including
unanswerable and Hindi/Marathi behavior. When resolved, P5 records the selected
threshold in versioned config (a finite number), and this audit's "explicitly
unset" state is superseded by the recorded decision.

## 5. Results

- Audit script: all checks as printed above; production gate disabled; loader
  fails closed on all four malformed classes.
- `tests/test_abstention.py::test_production_config_threshold_is_explicitly_unset`
  and `test_loader_rejects_non_numeric_or_non_finite_threshold` lock these facts
  in the offline suite.