# JobPilot

An AI agent that helps with my own job search: it reads a job description, compares it with my resume, scores the fit, finds skill gaps, drafts a tailored cover letter, and logs every application in a tracker.

> Weeks 1-4 done: parsers, matcher, writing tools, agent, CLI, tracker, insights, web UI, evaluation. See [eval/results.md](eval/results.md).

## Features

- **JD Parser**: job description → structured JSON (skills, seniority, salary, red flags)
- **Resume Parser**: PDF/text → structured profile
- **Match Scorer**: hybrid score (Python skill overlap + LLM explanation)
- **Gap Analyzer, Cover Letter Writer, Resume Tweaks**: evidence-only, never invents experience
- **Screening Checker**: requirement-by-requirement A–D grade instead of a fake "ATS score"
- **Application Tracker + Weekly Insights**: SQLite
- **Accounts** (online only): each person gets a private, saved tracker; guests can try it without signing up
- **Web UI**: Next.js + TypeScript in `web/`, talking to a FastAPI backend in `jobpilot/api/`

## Architecture

![JobPilot architecture: browser, Next.js website, FastAPI backend, Gemini and Postgres, and the five steps of one analysis](docs/architecture.svg)

## Run locally

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # then add your GEMINI_API_KEY
pytest
(cd web && npm ci)
```

## Use

```bash
./dev.sh                                                  # web UI on http://localhost:3000
./dev.sh --edit                                           # same, reloads on code changes (uses more memory)
```

Or with Docker: `docker compose up --build`.

Browser tests (fake LLM, no key needed): `cd web && npm run build && npx playwright install chromium && npm run test:e2e`.

```bash
python -m jobpilot run jd.txt resume.pdf --out report.md   # full pack
python -m jobpilot match jd.txt resume.pdf                 # score only
```

`run` parses both, scores the match, grades screening readiness (A-D), ranks skill gaps,
and, if the score is 40+ (or `--force`), writes a cover letter and resume bullet rewrites.
One full run is about 9 to 11 Gemini calls. If a later step fails (quota, network), you still get the rest,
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

Docker Compose setup and notes on a public demo: see [docs/deploy.md](docs/deploy.md).

## Ethics

No scraping of LinkedIn/JobStreet, no auto-applying. I review and send everything myself.
