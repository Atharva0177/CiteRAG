# P4-T08 refusal examples

Honest refusals only — every candidate ran the real pipeline; a
candidate that produced an answer is recorded as one (not a refusal).

## gold-final-v1-059 — cross_document

- Question: Compare the annual leave allowance and carry-forward policy for Northstar Analytics and Northwind Technologies employees.
- Mechanism: model abstention (answerer returned abstain=true; context judged insufficient)
- Reason: The context does not provide annual leave allowance or carry-forward policy for Northstar Analytics employees; only Northwind Technologies policies are detailed.
- Verifier records: 1

## gold-final-v1-002 — factoid

- Question: How many days of annual leave do Northstar Analytics employees get, and can unused days be carried forward?
- Mechanism: model abstention (answerer returned abstain=true; context judged insufficient)
- Reason: Conflicting annual leave entitlements and carry-forward limits across C1, C2, C3, and C4 for Northstar Analytics employees; no single definitive answer can be determined.
- Verifier records: 1

## gold-final-v1-038 — factoid

- Question: Within how long must CloudNest service credits be requested, and what is the monthly credit cap?
- Mechanism: all claims removed by the verifier (model insufficiency)
- Reason: verification removed all 1 factual claims; the context cannot support a grounded answer
- Verifier records: 1

## gold-final-v1-024 — multi_passage

- Question: What are Helios Renewables' FY2026 capacity, capital expenditure, and long-term capacity goals?
- Mechanism: all claims removed by the verifier (model insufficiency)
- Reason: verification removed all 1 factual claims; the context cannot support a grounded answer
- Verifier records: 1

## gold-final-v1-054 — multi_passage

- Question: What Recovery Point Objective does the CloudNest SLA define for Business and Enterprise plans?
- Mechanism: all claims removed by the verifier (model insufficiency)
- Reason: verification removed all 1 factual claims; the context cannot support a grounded answer
- Verifier records: 1

## gold-final-v1-064 — table

- Question: At what ambient temperature must the Atlas Sensor Hub operate without thermal shutdown, and for how long?
- Mechanism: all claims removed by the verifier (model insufficiency)
- Reason: verification removed all 1 factual claims; the context cannot support a grounded answer
- Verifier records: 1

## gold-final-v1-100 — unanswerable

- Question: Who is the CEO of Aetheris Systems according to the Q3 2026 financial and operational report?
- Mechanism: model abstention (answerer returned abstain=true; context judged insufficient)
- Reason: The provided context does not mention the CEO of Aetheris Systems.
- Verifier records: 1

## gold-final-v1-053 — unanswerable

- Question: What is the price of replacement filters for the AquaPure X200?
- Mechanism: model abstention (answerer returned abstain=true; context judged insufficient)
- Reason: The context does not contain any price information for replacement filters for the AquaPure X200.
- Verifier records: 1

## gold-final-v1-055 — unanswerable

- Question: What is the name of the Northstar Analytics CEO mentioned in the employee handbook?
- Mechanism: model abstention (answerer returned abstain=true; context judged insufficient)
- Reason: The context does not mention the name of the Northstar Analytics CEO.
- Verifier records: 1

## gold-final-v1-057 — unanswerable

- Question: What was the total revenue of Aetheris Systems for the full fiscal year 2026?
- Mechanism: model abstention (answerer returned abstain=true; context judged insufficient)
- Reason: The context provides Q3 2026 revenue and Q4 2026 guidance, but does not include Q1 2026 revenue or full fiscal year 2026 total revenue.
- Verifier records: 1

## gold-final-v1-091 — unanswerable

- Question: What is the dress code policy at Northstar Analytics?
- Mechanism: model abstention (answerer returned abstain=true; context judged insufficient)
- Reason: No dress code policy is present in the provided context.
- Verifier records: 1

## gold-final-v1-092 — unanswerable

- Question: What is Northwind Technologies' annual revenue?
- Mechanism: model abstention (answerer returned abstain=true; context judged insufficient)
- Reason: The context does not state Northwind Technologies' annual revenue; it only provides quarterly figures for Aetheris Systems and FY2025 revenue for an unnamed entity.
- Verifier records: 1

## gold-final-v1-093 — unanswerable

- Question: What is the purchase price of the AquaPure X200?
- Mechanism: model abstention (answerer returned abstain=true; context judged insufficient)
- Reason: The purchase price of the AquaPure X200 is not provided in the context.
- Verifier records: 1

## gold-final-v1-094 — unanswerable

- Question: What is the price of the Atlas Sensor Hub ASH-2?
- Mechanism: model abstention (answerer returned abstain=true; context judged insufficient)
- Reason: The provided context does not contain any price information for the Atlas Sensor Hub ASH-2.
- Verifier records: 1

## gold-final-v1-095 — unanswerable

- Question: What was the total financial cost of incident INC-2026-071?
- Mechanism: model abstention (answerer returned abstain=true; context judged insufficient)
- Reason: The provided context does not contain any financial cost information for incident INC-2026-071.
- Verifier records: 1

## gold-final-v1-096 — unanswerable

- Question: Helios Renewables में कर्मचारियों की कुल संख्या कितनी है?
- Mechanism: model abstention (answerer returned abstain=true; context judged insufficient)
- Reason: The provided context does not contain the total number of employees at Helios Renewables.
- Verifier records: 1

## gold-final-v1-097 — unanswerable

- Question: Which villages were included in the crop classification study?
- Mechanism: model abstention (answerer returned abstain=true; context judged insufficient)
- Reason: The context does not list the names of the villages included in the study.
- Verifier records: 1

## gold-final-v1-099 — unanswerable

- Question: What is the monthly cost of the CloudNest Starter plan?
- Mechanism: model abstention (answerer returned abstain=true; context judged insufficient)
- Reason: The context does not contain pricing information for the CloudNest Starter plan.
- Verifier records: 1

## gold-final-v1-101 — unanswerable

- Question: What home office equipment allowance does Northstar Analytics provide for employees who work remotely?
- Mechanism: model abstention (answerer returned abstain=true; context judged insufficient)
- Reason: The context does not contain information about Northstar Analytics providing a home office equipment allowance for remote employees.
- Verifier records: 1

