# P5-T01 owner review worksheet — gold final_v1 sample

Generated 2026-12-27 from `packages/eval/gold/final_v1.jsonl` (frozen rev-3) + stored PG block text. Task: TASKS.md P5-T01 Verify line — "sampled labels receive independent human review". Review notes context: `proof/P5/label_review.md`.

**How to verify each item:** open the source PDF named under "Source document" (owner copies live in `Test_RAG/`), go to the stated page, and check (a) the question is answerable exactly as labeled, (b) `expected_answer` matches what the document says, (c) the quoted block text below really supports the answer, (d) for unanswerable items (091/101) that no page of the document contains the answer. Tick the checkbox, then report verdicts; sign-off is recorded in `label_review.md` + TASKS.md.

## Sample items

### gold-final-v1-058 — [ ] approved  [ ] rejected

- **Question:** What is the annual leave allowance in days for Aetheris Systems employees?
- **Category/language:** table / en | **answerability:** page=answerable, chunk=answerable
- **Expected answer:** Aetheris Systems states annual PTO accrual in days by tenure tier: 18 days (144 hrs) per year for 0 to 2 years of service, 22 days (176 hrs) for 3 to 5 years, and 26 days for 6+ years. Accrual is bi-weekly starting on the first day of employment.
- **Source:** doc 11 (`Employee Handbook and HR Policies.pdf`), page 1, blocks [317], chunks ['table-part-317-0']
  - gold quote: > 0 to 2 Years & 18 Days (144 hrs) & 5.54 hrs & 5 Days (40 hrs)
  - stored block 317 text: > \begin{tabular}{cccc}
\thead{Tenure Tier} & \thead{Annual Accrual (Days)} & \thead{Bi-Weekly Rate (Hours)} & \thead{Max Year-End Carryover}\\
0 to 2 Years & 18 Days (144 hrs) & 5.54 hrs & 5 Days (40 hrs)\\
3 to 5 Years & 22 Days (176 hrs) & 6.77 hrs & 8 Days (64 hrs)\\
6+ Years & 26 Days (208 hrs) & 8.00 hrs & 10 Days (80 hrs)\\
\end{tabular}
- **Source:** doc 11 (`Employee Handbook and HR Policies.pdf`), page 1, blocks [316], chunks ['chunk-0000']
  - gold quote: > Full-time employees accrue Paid Time Off on a bi-weekly basis starting on their first day of employment.
  - stored block 316 text: > Full-time employees accrue Paid Time Off on a bi-weekly basis starting on their first day of employment.
PTO covers vacation, personal days, and non-medical family obligations. Unused PTO may be carried over
into the following calendar year up to a maximum cap; hours exceeding the cap on December 31 are
forfeited unless an approved Carryover Exception Form (HR-F112) is filed prior to November 15.
- **Review status:** second_pass_approved
- **Label review notes:** P5-T01 label re-review (2026-12-22): the draft labeled this near-miss unanswerable on a 'single figure' reading, but stored block 317 states the annual accrual in days by tenure tier (18/22/26), which answers the question directly. Relabeled answerable/table from the stored document text; see proof/P5/label_review.md.

### gold-final-v1-017 — [ ] approved  [ ] rejected

- **Question:** Which acceptance test report confirms that Atlas Sensor Hub release 2.4.1 passed its acceptance tests?
- **Category/language:** factoid / en | **answerability:** page=answerable, chunk=answerable
- **Expected answer:** Release 2.4.1 passed all five acceptance tests on hardware revision C, and the test report is QA-ASH-2026-014.
- **Source:** doc 4 (`02_product_technical_specification.pdf`), page 2, blocks [110], chunks ['chunk-0000']
  - gold quote: > Release 2.4.1 passed all five acceptance tests on hardware revision C.
  - stored block 110 text: > Release 2.4.1 passed all five acceptance tests on hardware revision C. The test report is QA-ASH-2026-014.
- **Review status:** second_pass_approved
- **Label review notes:** Block 110 is a Caption block; no chunk with chunk_type text covers it alone (chunk-0000 ends at block 107 per the chunk->blocks mapping), so chunk-level gold is not established and chunk_ids is null with chunk answerability partially_answerable. Page-level answer confirmed. Chunk-level gold established 2026-12-18 (chunker class-mapping repair): Caption is now an indexable class in parser_classes.yaml (schema_version 3, D-P1-01 addendum); block 110 is packed into doc 4 chunk-0000, which was re-chunked, re-embedded, and re-landed.

### gold-final-v1-062 — [ ] approved  [ ] rejected

- **Question:** खर्चे की वापसी (expense reimbursement) के लिए कौन-सा ईमेल पता इस्तेमाल करना चाहिए?
- **Category/language:** table / hi | **answerability:** page=answerable, chunk=answerable
- **Expected answer:** finance@northstar.example
- **Source:** doc 1 (`01_employee_handbook.pdf`), page 2, blocks [27, 28], chunks ['table-part-27-0', 'table-part-28-0']
  - gold quote: > Expense reimbursement & finance@northstar.example
  - stored block 27 text: > \begin{tabular}{cc}
Topic & Contact\\
Leave, benefits, workplace concerns & peopleops@northstar.example\\
Device, access, security incident & security@northstar.example\\
Expense reimbursement & finance@northstar.example\\
Facilities and office access & workplace@northstar.example\\
\end{tabular}
  - stored block 28 text: > \begin{tabular}{cc}
\thead{Topic} & \thead{Contact}\\
Leave, benefits, workplace concerns & peopleops@northstar.example\\
Device, access, security incident & security@northstar.example\\
Expense reimbursement & finance@northstar.example\\
Facilities and office access & workplace@northstar.example\\
\end{tabular}
- **Review status:** second_pass_approved
- **Label review notes:** Hindi-language question over English source (D-F11 multilingual-query intent). Table quote is the row substring without the trailing double backslash. 2026-12-24 revision (D-P5-06): the duplicate contact table at block 28 / table-part-28-0 (page 2, like block 27) is added to the source so a citation of either occurrence matches. Quote unchanged.

### gold-final-v1-065 — [ ] approved  [ ] rejected

- **Question:** INC-2026-071 घटनेला SEV-2 दर्जा कधी देण्यात आला?
- **Category/language:** table / mr | **answerability:** page=answerable, chunk=answerable
- **Expected answer:** 09:31 UTC — incident declared SEV-2 and customer support notified.
- **Source:** doc 5 (`03_customer_support_incident_report.pdf`), page 1, blocks [125], chunks ['table-part-125-0']
  - gold quote: > 09:31 & Incident declared SEV-2; customer support notified
  - stored block 125 text: > \begin{tabular}{cc}
\thead{Time (UTC)} & \thead{Event}\\
09:12 & Ingestion error rate exceeded the 5\% alert threshold.\\
09:18 & On-call engineer acknowledged the alert.\\
09:31 & Incident declared SEV-2; customer support notified.\\
09:47 & Investigation isolated elevated database connection wait time.\\
10:16 & A recent connection-pool configuration change identified as the likely trigger.\\
10:42 & Rollback initiated in the ingestion service.\\
11:08 & Error rate returned below 1\%; backlog drain began.\\
11:46 & Backlog cleared and incident marked resolved.\\
\end{tabular}
- **Source:** doc 5 (`03_customer_support_incident_report.pdf`), page 1, blocks [119], chunks ['chunk-0000']
  - gold quote: > Incident INC-2026-071 affected telemetry ingestion for a subset of Atlas Sensor Hub customers on 12 October 2026.
  - stored block 119 text: > Incident INC-2026-071 affected telemetry ingestion for a subset of Atlas Sensor Hub customers on 12 October 2026.
The incident began at 09:12 UTC and service was fully restored at 11:46 UTC. Customers could still collect readings
locally, but cloud dashboards showed delayed or missing updates.
- **Review status:** second_pass_approved
- **Label review notes:** Marathi-language question over English source. Timeline table row; resolution row of the same table is used by gold-draft-v1-076. 2026-12-24 revision (D-P5-06): the SEV-2 declaration date (12 October 2026) is also carried by the incident narrative (block 119, chunk-0000) and the answer summary uses it; the narrative source is added.

### gold-final-v1-091 — [ ] approved  [ ] rejected

- **Question:** What is the dress code policy at Northstar Analytics?
- **Category/language:** unanswerable / en | **answerability:** page=unanswerable, chunk=unanswerable
- **Expected answer:** None
- **Review status:** first_pass
- **Label review notes:** Absence verified against the full handbook (blocks 1-30): covers working hours, leave, remote work, devices, security reporting, expenses, travel, reviews, training, and contacts. No dress-code provision anywhere in the document.

### gold-final-v1-101 — [ ] approved  [ ] rejected

- **Question:** What home office equipment allowance does Northstar Analytics provide for employees who work remotely?
- **Category/language:** unanswerable / en | **answerability:** page=unanswerable, chunk=unanswerable
- **Expected answer:** None
- **Review status:** first_pass
- **Label review notes:** P5-T01 floor-restoration addition (2026-12-22, owner decision): the Northstar employee handbook (doc 1, 2 pages, 30 stored blocks) covers remote work (block 10: up to three days per week, company-managed device for restricted data) and travel reimbursement (block 17), but states no home-office equipment allowance or stipend anywhere. The one-time INR 25,000 home-office allowance and INR 1,200 monthly internet reimbursement exist only in the Northwind Technologies handbook (doc 2, block 49) — a different company; answering from doc 2 would be a company-attribution error. Added so the unanswerable share reaches 15/100 = 15% (D-F11 floor); see proof/P5/label_review.md.

## 050-removal sign-off — [ ] approved  [ ] rejected

Claim under review (label_review.md): draft item `gold-draft-v1-050` was removed as redundant with `gold-final-v1-052` — 050's quote is a figure-free prefix fragment while 052 anchors the full figure. Verify: compare the two entries below; 050 adds nothing 052 does not cover better.

### draft 050 (removed)
- **Question:** What was Aetheris Systems' total consolidated revenue in Q3 2026 and how did it change year over year?
- **Expected answer:** Total consolidated revenue was $142.8 million in Q3 2026, a 14.2% year-over-year increase from $125.0 million in Q3 2025.
- Source: doc 13, page 1, blocks [351]
  - quote: > generating total consolidated revenue of

### final 052 (kept)
- **Question:** According to the Q3 2026 income statement table, what is the total revenue line and its year-over-year change?
- **Expected answer:** The income statement table lists total revenue of $142.8 million for Q3 2026, up +14.2% year over year (from $125.0 million in Q3 2025).
- Source: doc 13, page 1, blocks [354]
  - quote: > Total Revenue & \$125.0 & \$136.4 & \$142.8 & +14.2\%
- Source: doc 13, page 1, blocks [353]
  - quote: > | Total Revenue | $125.0 | $136.4 | $142.8 | +14.2% |
