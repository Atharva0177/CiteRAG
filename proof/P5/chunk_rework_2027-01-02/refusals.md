# P4-T08 refusal examples

Honest refusals only — every candidate ran the real pipeline; a
candidate that produced an answer is recorded as one (not a refusal).

## gold-final-v1-002 — factoid

- Question: How many days of annual leave do Northstar Analytics employees get, and can unused days be carried forward?
- Mechanism: model abstention (answerer returned abstain=true; context judged insufficient)
- Reason: Conflicting annual leave and carry-forward policies across chunks (C1/C8: 24 days, up to 10 days; C4: up to 5 days; C5: tenure-based 18–26 days with 5–10 days carryover; C6: 18 days; C7: PTO with cap) prevent a single definitive answer for Northstar Analytics employees.
- Verifier records: 1

## gold-final-v1-038 — factoid

- Question: Within how long must CloudNest service credits be requested, and what is the monthly credit cap?
- Mechanism: all claims removed by the verifier (model insufficiency)
- Reason: verification removed all 1 factual claims; the context cannot support a grounded answer
- Verifier records: 1

## gold-final-v1-054 — multi_passage

- Question: What Recovery Point Objective does the CloudNest SLA define for Business and Enterprise plans?
- Mechanism: all claims removed by the verifier (model insufficiency)
- Reason: verification removed all 1 factual claims; the context cannot support a grounded answer
- Verifier records: 1

## gold-final-v1-058 — table

- Question: What is the annual leave allowance in days for Aetheris Systems employees?
- Mechanism: model abstention (answerer returned abstain=true; context judged insufficient)
- Reason: Conflicting annual leave allowances across chunks (18, 24, 18/22/26 days) without a definitive Aetheris Systems policy.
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
- Reason: The context provides Q3 2026 revenue and Q4 2026 guidance, but does not provide Q1 2026 revenue or full fiscal year 2026 total revenue.
- Verifier records: 1

## gold-final-v1-091 — unanswerable

- Question: What is the dress code policy at Northstar Analytics?
- Mechanism: model abstention (answerer returned abstain=true; context judged insufficient)
- Reason: The provided context does not contain any information about a dress code policy at Northstar Analytics.
- Verifier records: 1

## gold-final-v1-092 — unanswerable

- Question: What is Northwind Technologies' annual revenue?
- Mechanism: model abstention (answerer returned abstain=true; context judged insufficient)
- Reason: The context does not provide Northwind Technologies' annual revenue; it only includes quarterly revenue figures, ARR, and regional revenue breakdowns.
- Verifier records: 1

## gold-final-v1-093 — unanswerable

- Question: What is the purchase price of the AquaPure X200?
- Mechanism: model abstention (answerer returned abstain=true; context judged insufficient)
- Reason: The purchase price of the AquaPure X200 is not mentioned in the provided context.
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
- Reason: The provided context does not contain any information about the total number of employees at Helios Renewables.
- Verifier records: 1

## gold-final-v1-097 — unanswerable

- Question: Which villages were included in the crop classification study?
- Mechanism: model abstention (answerer returned abstain=true; context judged insufficient)
- Reason: The context does not list the names of any villages included in the study.
- Verifier records: 1

## gold-final-v1-099 — unanswerable

- Question: What is the monthly cost of the CloudNest Starter plan?
- Mechanism: model abstention (answerer returned abstain=true; context judged insufficient)
- Reason: The context does not contain pricing information for any CloudNest plan.
- Verifier records: 1

## gold-final-v1-101 — unanswerable

- Question: What home office equipment allowance does Northstar Analytics provide for employees who work remotely?
- Mechanism: model abstention (answerer returned abstain=true; context judged insufficient)
- Reason: Context contains conflicting home office equipment allowances for Northstar Analytics: C1 states INR 25,000 one-time allowance, while C3 states $1,250 one-time stipend; no single definitive answer can be determined.
- Verifier records: 1

