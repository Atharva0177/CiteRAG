# P4-T08 refusal examples

Honest refusals only — every candidate ran the real pipeline; a
candidate that produced an answer is recorded as one (not a refusal).

## gold-draft-v1-059 — cross_document

- Question: Compare the annual leave allowance and carry-forward policy for Northstar Analytics and Northwind Technologies employees.
- Mechanism: model abstention (answerer returned abstain=true; context judged insufficient)
- Reason: Context does not provide annual leave allowance or carry-forward policy for Northstar Analytics employees.
- Verifier records: 1

## gold-draft-v1-002 — factoid

- Question: How many days of annual leave do Northstar Analytics employees get, and can unused days be carried forward?
- Mechanism: model abstention (answerer returned abstain=true; context judged insufficient)
- Reason: Conflicting annual leave and carry-forward figures across Northstar Analytics documents (C1, C2, C3, C4) prevent a single definitive answer.
- Verifier records: 1

## gold-draft-v1-024 — multi_passage

- Question: What are Helios Renewables' FY2026 capacity, capital expenditure, and long-term capacity goals?
- Mechanism: all claims removed by the verifier (model insufficiency)
- Reason: verification removed all 1 factual claims; the context cannot support a grounded answer
- Verifier records: 1

## gold-draft-v1-054 — multi_passage

- Question: What Recovery Point Objective does the CloudNest SLA define for Business and Enterprise plans?
- Mechanism: all claims removed by the verifier (model insufficiency)
- Reason: verification removed all 1 factual claims; the context cannot support a grounded answer
- Verifier records: 1

## gold-draft-v1-100 — unanswerable

- Question: Who is the CEO of Aetheris Systems according to the Q3 2026 financial and operational report?
- Mechanism: model abstention (answerer returned abstain=true; context judged insufficient)
- Reason: The provided context does not mention the CEO of Aetheris Systems.
- Verifier records: 1

## gold-draft-v1-053 — unanswerable

- Question: What is the price of replacement filters for the AquaPure X200?
- Mechanism: model abstention (answerer returned abstain=true; context judged insufficient)
- Reason: The provided context does not contain any price information for replacement filters for the AquaPure X200.
- Verifier records: 1

## gold-draft-v1-055 — unanswerable

- Question: What is the name of the Northstar Analytics CEO mentioned in the employee handbook?
- Mechanism: model abstention (answerer returned abstain=true; context judged insufficient)
- Reason: The context does not mention the name of the Northstar Analytics CEO.
- Verifier records: 1

## gold-draft-v1-057 — unanswerable

- Question: What was the total revenue of Aetheris Systems for the full fiscal year 2026?
- Mechanism: model abstention (answerer returned abstain=true; context judged insufficient)
- Reason: The context provides Q3 2026 revenue and Q4 2026 guidance, but does not include Q1 or Q2 2026 revenue figures needed to calculate the full fiscal year 2026 total revenue.
- Verifier records: 1

