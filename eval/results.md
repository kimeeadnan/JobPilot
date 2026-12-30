# Evaluation Results

Run: 2026-12-30 23:28 · model `gemini-2.5-flash` · 8 job descriptions · 16 job/candidate pairs

Dataset: `eval/dataset/` (fictional postings and candidates). Human scores were set by hand before running the system. Small dataset, so treat numbers as indicative, not definitive.

## 1. JD parser

| Metric | Score |
|---|---|
| Required skills precision | 1.00 |
| Required skills recall | 1.00 |
| Required skills F1 | 1.00 |
| Nice-to-have skills F1 | 1.00 |
| Seniority accuracy | 88% |
| Salary exact match | 100% |
| Red-flag detection accuracy | 100% |

<details><summary>Per job</summary>

| Job | Req. F1 | Seniority | Salary | Red flags | Extracted required skills |
|---|---|---|---|---|---|
| j1_junior_ai | 1.00 | ✓ junior | ✓ | ✓ 0 | Python, PyTorch, LLMs / RAG, Docker |
| j2_grad_data_analyst | 1.00 | ✓ junior | ✓ | ✓ 0 | SQL, Excel, Power BI / Tableau |
| j3_frontend_react | 1.00 | ✗ junior | ✓ | ✓ 0 | JavaScript, TypeScript, React, HTML, CSS, Git |
| j4_senior_ml | 1.00 | ✓ senior | ✓ | ✓ 0 | Python, Kubernetes, MLflow / Kubeflow, Apache Spark, AWS |
| j5_backend_node | 1.00 | ✓ mid | ✓ | ✓ 0 | Node.js, PostgreSQL, Docker, REST APIs |
| j6_bm_php | 1.00 | ✓ junior | ✓ | ✓ 0 | PHP, Laravel, MySQL, Git |
| j7_red_flag_intern | 1.00 | ✓ intern | ✓ | ✓ 4 | Machine Learning, Python |
| j8_junior_ds | 1.00 | ✓ junior | ✓ | ✓ 0 | Python, scikit-learn, SQL, pandas |

</details>

## 2. Match score vs human judgement

Hybrid = JobPilot's score (Python formula over matched skills + experience). LLM-only = asking Gemini directly for a 0-100 score.

| System | MAE ↓ | Spearman ↑ | Band accuracy ↑ |
|---|---|---|---|
| Hybrid (JobPilot) | 6.5 | 0.86 | 100% |
| LLM-only baseline | 7.5 | 0.87 | 88% |

Bands: low < 40 ≤ mid < 70 ≤ high. Spearman = does it rank pairs in the same order as the human.

<details><summary>Per pair</summary>

| Job | Candidate | Human | Hybrid | LLM-only |
|---|---|---|---|---|
| j1_junior_ai | c1_ai_grad | 85 | 90 | 95 |
| j1_junior_ai | c2_web_dev | 25 | 30 | 25 |
| j2_grad_data_analyst | c1_ai_grad | 45 | 47 | 75 |
| j2_grad_data_analyst | c2_web_dev | 15 | 33 | 40 |
| j3_frontend_react | c1_ai_grad | 10 | 13 | 10 |
| j3_frontend_react | c2_web_dev | 92 | 90 | 95 |
| j4_senior_ml | c1_ai_grad | 15 | 13 | 10 |
| j4_senior_ml | c2_web_dev | 10 | 15 | 10 |
| j5_backend_node | c1_ai_grad | 20 | 18 | 25 |
| j5_backend_node | c2_web_dev | 90 | 93 | 95 |
| j6_bm_php | c1_ai_grad | 15 | 25 | 30 |
| j6_bm_php | c2_web_dev | 30 | 25 | 30 |
| j7_red_flag_intern | c1_ai_grad | 40 | 40 | 40 |
| j7_red_flag_intern | c2_web_dev | 15 | 0 | 0 |
| j8_junior_ds | c1_ai_grad | 88 | 100 | 95 |
| j8_junior_ds | c2_web_dev | 15 | 0 | 15 |

</details>

## 3. Faithfulness (cover letters and bullets)

Letters written for the 6 pairs scoring ≥ 40.

| Metric | Value |
|---|---|
| Claims made | 38 |
| Unproven claims in first drafts | 5 |
| Overstated sentences in first drafts | 4 |
| Overstated sentences after the check | 0 (shown to the user as warnings) |
| Letters sent back for a fix | 4 |
| Unproven claims after the check | 0 (shown to the user as warnings) |
| Bullet rewrites kept | 16 |
| Bullet rewrites dropped by honesty check | 2 |

Overstated sentences are found by the app's own LLM check, so treat that count as a trend, not a guarantee: it can miss some.

## 4. Cost and speed

| Stage | Items | LLM calls | Calls/item | Input tokens | Output tokens | Avg latency |
|---|---|---|---|---|---|---|
| jd_parse | 8 | 8 | 1.0 | 10,383 | 1,310 | 1.1s |
| match | 16 | 15 | 0.9 | 7,563 | 1,477 | 5.4s |
| baseline | 16 | 16 | 1.0 | 8,406 | 872 | 4.3s |
| cover_letter | 6 | 20 | 3.3 | 20,819 | 5,726 | 7.4s |
| bullets | 6 | 6 | 1.0 | 3,342 | 1,299 | 2.4s |

Latency is per call as seen by the app, including any free-tier rate-limit waits and retries.
