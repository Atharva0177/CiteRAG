# P4-T08 refusal examples

Honest refusals only — every candidate ran the real pipeline; a
candidate that produced an answer is recorded as one (not a refusal).

## gold-final-v1-059 — cross_document

- Question: Compare the annual leave allowance and carry-forward policy for Northstar Analytics and Northwind Technologies employees.
- Mechanism: retrieval abstention (refused before the answer pipeline ran)
- Reason: Retrieval confidence for that question is below the calibrated abstention threshold; I will not answer without grounding.
- Verifier records: 0

## gold-final-v1-083 — cross_document

- Question: How do Northstar Analytics and Aetheris Systems each structure remote and hybrid work?
- Mechanism: retrieval abstention (refused before the answer pipeline ran)
- Reason: Retrieval confidence for that question is below the calibrated abstention threshold; I will not answer without grounding.
- Verifier records: 0

## gold-final-v1-085 — cross_document

- Question: Northwind और Aetheris में parental leave के लिए कितनी सेवा पूरी करना आवश्यक है?
- Mechanism: retrieval abstention (refused before the answer pipeline ran)
- Reason: Retrieval confidence for that question is below the calibrated abstention threshold; I will not answer without grounding.
- Verifier records: 0

## gold-final-v1-088 — cross_document

- Question: Compare the home office support that Northwind Technologies provides for approved hybrid or remote work with what Aetheris Systems provides for Permanent Remote Status employees.
- Mechanism: retrieval abstention (refused before the answer pipeline ran)
- Reason: Retrieval confidence for that question is below the calibrated abstention threshold; I will not answer without grounding.
- Verifier records: 0

## gold-final-v1-089 — cross_document

- Question: Atlas Sensor Hub specification मधील outage buffering वचन आणि INC-2026-071 नंतर काय निष्कर्ष निघाला?
- Mechanism: retrieval abstention (refused before the answer pipeline ran)
- Reason: Retrieval confidence for that question is below the calibrated abstention threshold; I will not answer without grounding.
- Verifier records: 0

## gold-final-v1-090 — cross_document

- Question: How do Northwind Technologies and Aetheris Systems each allow confidential reporting of misconduct or ethics violations?
- Mechanism: retrieval abstention (refused before the answer pipeline ran)
- Reason: Retrieval confidence for that question is below the calibrated abstention threshold; I will not answer without grounding.
- Verifier records: 0

## gold-final-v1-002 — factoid

- Question: How many days of annual leave do Northstar Analytics employees get, and can unused days be carried forward?
- Mechanism: model abstention (answerer returned abstain=true; context judged insufficient)
- Reason: Conflicting annual leave and carry-forward figures across Northstar Analytics documents (C1, C2, C3, C4) prevent a single definitive answer.
- Verifier records: 1

## gold-final-v1-020 — factoid

- Question: How did the team resolve incident INC-2026-071 and drain the backlog?
- Mechanism: retrieval abstention (refused before the answer pipeline ran)
- Reason: Retrieval confidence for that question is below the calibrated abstention threshold; I will not answer without grounding.
- Verifier records: 0

## gold-final-v1-028 — factoid

- Question: How was the crop study dataset split between training, validation, and testing, and why?
- Mechanism: retrieval abstention (refused before the answer pipeline ran)
- Reason: Retrieval confidence for that question is below the calibrated abstention threshold; I will not answer without grounding.
- Verifier records: 0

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

## gold-final-v1-074 — multi_passage

- Question: AquaPure X200 चे पाणी कडू किंवा मिठासारखे लागल्यास काय करावे, आणि RO membrane किती काळाने बदलायची?
- Mechanism: retrieval abstention (refused before the answer pipeline ran)
- Reason: Retrieval confidence for that question is below the calibrated abstention threshold; I will not answer without grounding.
- Verifier records: 0

## gold-final-v1-081 — multi_passage

- Question: For an Aetheris employee with 6+ years of tenure, what is the maximum year-end PTO carryover, and by what date must the Carryover Exception Form be filed to exceed the cap?
- Mechanism: retrieval abstention (refused before the answer pipeline ran)
- Reason: Retrieval confidence for that question is below the calibrated abstention threshold; I will not answer without grounding.
- Verifier records: 0

## gold-final-v1-082 — multi_passage

- Question: Which AquaPure error code directs the user to replace the RO membrane, and what stage and replacement interval does the filter table assign to that membrane?
- Mechanism: retrieval abstention (refused before the answer pipeline ran)
- Reason: Retrieval confidence for that question is below the calibrated abstention threshold; I will not answer without grounding.
- Verifier records: 0

## gold-final-v1-058 — table

- Question: What is the annual leave allowance in days for Aetheris Systems employees?
- Mechanism: model abstention (answerer returned abstain=true; context judged insufficient)
- Reason: Conflicting annual leave allowances across chunks for Aetheris Systems: C1 does not state annual leave days, C2 states 18 working days, C3 states 24 days, and C4 states 18/22/26 days by tenure tier.
- Verifier records: 1

## gold-final-v1-062 — table

- Question: खर्चे की वापसी (expense reimbursement) के लिए कौन-सा ईमेल पता इस्तेमाल करना चाहिए?
- Mechanism: retrieval abstention (refused before the answer pipeline ran)
- Reason: Retrieval confidence for that question is below the calibrated abstention threshold; I will not answer without grounding.
- Verifier records: 0

## gold-final-v1-066 — table

- Question: Which corrective action was still in progress when the INC-2026-071 report was approved, and who owns it?
- Mechanism: retrieval abstention (refused before the answer pipeline ran)
- Reason: Retrieval confidence for that question is below the calibrated abstention threshold; I will not answer without grounding.
- Verifier records: 0

## gold-final-v1-026 — table

- Question: What sick leave allowance does the Northwind leave table list, and does it carry forward?
- Mechanism: retrieval abstention (refused before the answer pipeline ran)
- Reason: Retrieval confidence for that question is below the calibrated abstention threshold; I will not answer without grounding.
- Verifier records: 0

## gold-final-v1-064 — table

- Question: At what ambient temperature must the Atlas Sensor Hub operate without thermal shutdown, and for how long?
- Mechanism: all claims removed by the verifier (model insufficiency)
- Reason: verification removed all 1 factual claims; the context cannot support a grounded answer
- Verifier records: 1

## gold-final-v1-056 — unanswerable

- Question: According to the Northstar employee handbook, what notice period must an employee give when resigning?
- Mechanism: retrieval abstention (refused before the answer pipeline ran)
- Reason: Retrieval confidence for that question is below the calibrated abstention threshold; I will not answer without grounding.
- Verifier records: 0

## gold-final-v1-100 — unanswerable

- Question: Who is the CEO of Aetheris Systems according to the Q3 2026 financial and operational report?
- Mechanism: model abstention (answerer returned abstain=true; context judged insufficient)
- Reason: The provided context does not mention the CEO of Aetheris Systems.
- Verifier records: 1

## gold-final-v1-053 — unanswerable

- Question: What is the price of replacement filters for the AquaPure X200?
- Mechanism: retrieval abstention (refused before the answer pipeline ran)
- Reason: Retrieval confidence for that question is below the calibrated abstention threshold; I will not answer without grounding.
- Verifier records: 0

## gold-final-v1-055 — unanswerable

- Question: What is the name of the Northstar Analytics CEO mentioned in the employee handbook?
- Mechanism: retrieval abstention (refused before the answer pipeline ran)
- Reason: Retrieval confidence for that question is below the calibrated abstention threshold; I will not answer without grounding.
- Verifier records: 0

## gold-final-v1-057 — unanswerable

- Question: What was the total revenue of Aetheris Systems for the full fiscal year 2026?
- Mechanism: model abstention (answerer returned abstain=true; context judged insufficient)
- Reason: The context provides Q3 2026 revenue and Q4 2026 guidance, but does not include Q1 or Q2 2026 revenue figures needed to calculate the full fiscal year 2026 total revenue.
- Verifier records: 1

## gold-final-v1-091 — unanswerable

- Question: What is the dress code policy at Northstar Analytics?
- Mechanism: retrieval abstention (refused before the answer pipeline ran)
- Reason: Retrieval confidence for that question is below the calibrated abstention threshold; I will not answer without grounding.
- Verifier records: 0

## gold-final-v1-092 — unanswerable

- Question: What is Northwind Technologies' annual revenue?
- Mechanism: retrieval abstention (refused before the answer pipeline ran)
- Reason: Retrieval confidence for that question is below the calibrated abstention threshold; I will not answer without grounding.
- Verifier records: 0

## gold-final-v1-093 — unanswerable

- Question: What is the purchase price of the AquaPure X200?
- Mechanism: retrieval abstention (refused before the answer pipeline ran)
- Reason: Retrieval confidence for that question is below the calibrated abstention threshold; I will not answer without grounding.
- Verifier records: 0

## gold-final-v1-094 — unanswerable

- Question: What is the price of the Atlas Sensor Hub ASH-2?
- Mechanism: retrieval abstention (refused before the answer pipeline ran)
- Reason: Retrieval confidence for that question is below the calibrated abstention threshold; I will not answer without grounding.
- Verifier records: 0

## gold-final-v1-095 — unanswerable

- Question: What was the total financial cost of incident INC-2026-071?
- Mechanism: retrieval abstention (refused before the answer pipeline ran)
- Reason: Retrieval confidence for that question is below the calibrated abstention threshold; I will not answer without grounding.
- Verifier records: 0

## gold-final-v1-096 — unanswerable

- Question: Helios Renewables में कर्मचारियों की कुल संख्या कितनी है?
- Mechanism: retrieval abstention (refused before the answer pipeline ran)
- Reason: Retrieval confidence for that question is below the calibrated abstention threshold; I will not answer without grounding.
- Verifier records: 0

## gold-final-v1-097 — unanswerable

- Question: Which villages were included in the crop classification study?
- Mechanism: retrieval abstention (refused before the answer pipeline ran)
- Reason: Retrieval confidence for that question is below the calibrated abstention threshold; I will not answer without grounding.
- Verifier records: 0

## gold-final-v1-098 — unanswerable

- Question: What is the name of the Finance Controller who owns the finance and procurement policy?
- Mechanism: retrieval abstention (refused before the answer pipeline ran)
- Reason: Retrieval confidence for that question is below the calibrated abstention threshold; I will not answer without grounding.
- Verifier records: 0

## gold-final-v1-099 — unanswerable

- Question: What is the monthly cost of the CloudNest Starter plan?
- Mechanism: retrieval abstention (refused before the answer pipeline ran)
- Reason: Retrieval confidence for that question is below the calibrated abstention threshold; I will not answer without grounding.
- Verifier records: 0

## gold-final-v1-101 — unanswerable

- Question: What home office equipment allowance does Northstar Analytics provide for employees who work remotely?
- Mechanism: retrieval abstention (refused before the answer pipeline ran)
- Reason: Retrieval confidence for that question is below the calibrated abstention threshold; I will not answer without grounding.
- Verifier records: 0

