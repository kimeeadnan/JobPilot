# JobPilot

An AI agent that helps with my own job search: it reads a job description, compares it with my resume, scores the fit, finds skill gaps, drafts a tailored cover letter, and logs every application in a tracker.

> Weeks 1-4 done: parsers, matcher, writing tools, agent, CLI, tracker, insights, Streamlit UI, evaluation. See [eval/results.md](eval/results.md).

## Features

- **JD Parser**: job description → structured JSON (skills, seniority, salary, red flags)
- **Resume Parser**: PDF/text → structured profile
- **Match Scorer**: hybrid score (Python skill overlap + LLM explanation)
- **Gap Analyzer, Cover Letter Writer, Resume Tweaks**: evidence-only, never invents experience
- **Screening Checker**: requirement-by-requirement A–D grade instead of a fake "ATS score"
- **Application Tracker + Weekly Insights**: SQLite
- **Streamlit UI**, with a Docker image ready for Hugging Face Spaces

## Run locally

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # then add your GEMINI_API_KEY
pytest
```

## Use

```bash
streamlit run app.py                                      # web UI
```

```bash
python -m jobpilot run jd.txt resume.pdf --out report.md   # full pack
python -m jobpilot match jd.txt resume.pdf                 # score only
```

`run` parses both, scores the match, grades screening readiness (A-D), ranks skill gaps,
and, if the score is 40+ (or `--force`), writes a cover letter and resume bullet rewrites.
One full run is about 8 Gemini calls. If a later step fails (quota, network), you still get the rest,
with the failed step listed at the top. Add `--save` to put it in the tracker.

```bash
python -m jobpilot track list                  # tracker (SQLite, data/jobpilot.db)
python -m jobpilot track status 3 interview    # saved | applied | interview | rejected | offer
python -m jobpilot insights                    # this week's stats + tips
```

## Evaluation

```bash
python -m eval.run_eval --letters
```

Runs a small labelled dataset (`eval/dataset/`, fictional postings and candidates) and writes
[eval/results.md](eval/results.md): JD-parsing accuracy, match score vs human judgement
(compared with just asking the LLM for a score), cover-letter faithfulness, and cost/latency.
LLM responses are cached in `eval/.cache.json`, so re-runs are free.

## Deploy

Docker image for local use or Hugging Face Spaces: see [docs/deploy.md](docs/deploy.md).

## Ethics

No scraping of LinkedIn/JobStreet, no auto-applying. I review and send everything myself.
