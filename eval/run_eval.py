"""Evaluation runner.

    python -m eval.run_eval                  # JD parsing + match scores vs human labels + LLM-only baseline
    python -m eval.run_eval --letters        # also cover-letter / bullet faithfulness (more calls)
    python -m eval.run_eval --limit 2        # first 2 jobs only (quick check)

What it measures (dataset in eval/dataset/, all fictional):
  1. JD parser: skill precision/recall/F1, seniority, salary, red-flag detection vs gold labels.
  2. Match score: hybrid score vs hand-set human scores (MAE, Spearman rank correlation,
     band accuracy), compared with a baseline that just asks the LLM for a 0-100 score.
  3. Faithfulness: unproven claims in cover letters (first draft vs final), dishonest bullets dropped.
  4. Cost/speed: LLM calls, tokens and latency per stage.

Every LLM response is cached in eval/.cache.json, so an interrupted run (rate limits)
can just be started again. Writes eval/results.md and eval/runs/latest.json.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import datetime
from pathlib import Path

from pydantic import BaseModel, Field

from eval.cache import CachedClient, CallRecord
from eval.metrics import band, mae, mean, skill_prf, spearman
from jobpilot.llm import prompts
from jobpilot.llm.client import get_client
from jobpilot.schemas import JobPosting, MatchResult, ResumeProfile
from jobpilot.tools.bullets import rewrite_bullets
from jobpilot.tools.cover_letter import write_cover_letter
from jobpilot.tools.jd_parser import parse_jd
from jobpilot.tools.matcher import match

HERE = Path(__file__).parent
DATASET = HERE / "dataset"
CACHE = HERE / ".cache.json"
RESULTS_MD = HERE / "results.md"
RUN_JSON = HERE / "runs" / "latest.json"
LETTER_MIN_SCORE = 40  # same rule as the agent: only write letters for decent matches

log = logging.getLogger("eval")


class BaselineScore(BaseModel):
    score: int = Field(ge=0, le=100)
    reason: str = Field(default="", description="One sentence.")


# --- data ----------------------------------------------------------------------


def load_dataset(path: Path = DATASET) -> tuple[list[dict], dict[str, ResumeProfile], list[dict]]:
    jobs = json.loads((path / "jobs.json").read_text(encoding="utf-8"))
    candidates = {
        cid: ResumeProfile(**data)
        for cid, data in json.loads((path / "candidates.json").read_text(encoding="utf-8")).items()
    }
    pairs = json.loads((path / "labels.json").read_text(encoding="utf-8"))["pairs"]
    return jobs, candidates, pairs


# --- stage accounting ----------------------------------------------------------


class Stages:
    """Groups the client's call records by eval stage (jd / match / baseline / letters)."""

    def __init__(self, client: CachedClient) -> None:
        self.client = client
        self.by_stage: dict[str, list[CallRecord]] = {}
        self.items: dict[str, int] = {}

    def run(self, stage: str, fn, *args, **kwargs):
        start = len(self.client.records)
        try:
            return fn(*args, **kwargs)
        finally:
            self.by_stage.setdefault(stage, []).extend(self.client.records[start:])
            self.items[stage] = self.items.get(stage, 0) + 1

    def summary(self) -> dict[str, dict]:
        out = {}
        for stage, recs in self.by_stage.items():
            n = self.items[stage]
            out[stage] = {
                "items": n,
                "calls": len(recs),
                "cached_calls": sum(r.cached for r in recs),
                "calls_per_item": len(recs) / n if n else 0,
                "input_tokens": sum(r.input_tokens for r in recs),
                "output_tokens": sum(r.output_tokens for r in recs),
                "avg_latency_s": mean([r.seconds for r in recs]),
            }
        return out


# --- stages --------------------------------------------------------------------


def score_jd(parsed: JobPosting, gold: dict) -> dict:
    req = skill_prf(parsed.required_skills, gold["required_skills"])
    nice = skill_prf(parsed.nice_to_have_skills, gold["nice_to_have_skills"])
    return {
        "required": req,
        "nice": nice,
        "seniority_ok": parsed.seniority == gold["seniority"],
        "salary_ok": (parsed.salary_min_myr, parsed.salary_max_myr) == (gold["salary_min_myr"], gold["salary_max_myr"]),
        "red_flag_ok": bool(parsed.red_flags) == gold["has_red_flags"],
        "pred_required": parsed.required_skills,
        "pred_nice": parsed.nice_to_have_skills,
        "pred_seniority": parsed.seniority,
        "red_flags": parsed.red_flags,
    }


def baseline_score(jd_text: str, resume: ResumeProfile, client) -> int:
    out = client.structured(
        prompts.BASELINE_SCORE_USER.format(jd_text=jd_text, resume_json=resume.model_dump_json()),
        BaselineScore,
        system=prompts.BASELINE_SCORE_SYSTEM,
    )
    return out.score


def run_eval(
    jobs: list[dict],
    candidates: dict[str, ResumeProfile],
    pairs: list[dict],
    client: CachedClient,
    *,
    baseline: bool = True,
    letters: bool = False,
) -> dict:
    stages = Stages(client)
    errors: list[str] = []

    # 1. JD parsing
    parsed: dict[str, JobPosting] = {}
    jd_rows = []
    for job in jobs:
        log.info("JD  %s", job["id"])
        try:
            parsed[job["id"]] = stages.run("jd_parse", parse_jd, job["jd_text"], client)
            jd_rows.append({"id": job["id"], **score_jd(parsed[job["id"]], job["gold"])})
        except Exception as err:  # noqa: BLE001 - keep going, report at the end
            errors.append(f"jd {job['id']}: {type(err).__name__}: {err}")

    # 2. Match scores (+ baseline)
    jd_text = {j["id"]: j["jd_text"] for j in jobs}
    pair_rows = []
    matches: dict[tuple[str, str], MatchResult] = {}
    for p in pairs:
        if p["job"] not in parsed:
            continue
        resume = candidates[p["candidate"]]
        log.info("PAIR %s x %s", p["job"], p["candidate"])
        try:
            m = stages.run("match", match, parsed[p["job"]], resume, client, explain=False)
            matches[(p["job"], p["candidate"])] = m
            row = {**p, "hybrid": m.score, "missing": m.missing_skills}
            if baseline:
                row["baseline"] = stages.run("baseline", baseline_score, jd_text[p["job"]], resume, client)
            pair_rows.append(row)
        except Exception as err:  # noqa: BLE001
            errors.append(f"pair {p['job']} x {p['candidate']}: {type(err).__name__}: {err}")

    # 3. Faithfulness of the writing tools
    letter_rows = []
    if letters:
        for (job_id, cand_id), m in matches.items():
            if m.score < LETTER_MIN_SCORE:
                continue
            log.info("LETTER %s x %s", job_id, cand_id)
            resume = candidates[cand_id]
            try:
                letter = stages.run("cover_letter", write_cover_letter, parsed[job_id], resume, m, client)
                bullets = stages.run("bullets", rewrite_bullets, parsed[job_id], resume, m, client)
                letter_rows.append(
                    {
                        "job": job_id,
                        "candidate": cand_id,
                        "claims": len(letter.claims),
                        "first_draft_unsupported": letter.first_draft_unsupported,
                        "final_unsupported": len(letter.unsupported_claims),
                        "first_draft_overstated": letter.first_draft_overstatements,
                        "final_overstated": len(letter.overstatements),
                        "revisions": letter.revisions,
                        "bullets_kept": len(bullets.bullets),
                        "bullets_dropped": bullets.dropped,
                    }
                )
            except Exception as err:  # noqa: BLE001
                errors.append(f"letter {job_id} x {cand_id}: {type(err).__name__}: {err}")

    return {
        "jd": jd_rows,
        "pairs": pair_rows,
        "letters": letter_rows,
        "cost": stages.summary(),
        "errors": errors,
    }


# --- summary -------------------------------------------------------------------


def summarize(results: dict) -> dict:
    jd = results["jd"]
    pairs = results["pairs"]

    def avg_prf(key: str, field: str) -> float | None:
        return mean([r[key][field] for r in jd if r[key] is not None])

    s: dict = {
        "jd": {
            "n": len(jd),
            "required_precision": avg_prf("required", "precision"),
            "required_recall": avg_prf("required", "recall"),
            "required_f1": avg_prf("required", "f1"),
            "nice_f1": avg_prf("nice", "f1"),
            "seniority_acc": mean([r["seniority_ok"] for r in jd]),
            "salary_acc": mean([r["salary_ok"] for r in jd]),
            "red_flag_acc": mean([r["red_flag_ok"] for r in jd]),
        },
        "match": {"n": len(pairs)},
    }

    human = [p["human_score"] for p in pairs]
    systems = ["hybrid"] + (["baseline"] if pairs and "baseline" in pairs[0] else [])
    for name in systems:
        pred = [p[name] for p in pairs]
        s["match"][name] = {
            "mae": mae(pred, human) if pairs else None,
            "spearman": spearman(pred, human),
            "band_acc": mean([band(x) == band(h) for x, h in zip(pred, human, strict=True)]),
        }

    letters = results["letters"]
    if letters:
        claims = sum(r["claims"] for r in letters)
        s["letters"] = {
            "n": len(letters),
            "claims": claims,
            "first_draft_unsupported": sum(r["first_draft_unsupported"] for r in letters),
            "final_unsupported": sum(r["final_unsupported"] for r in letters),
            "first_draft_overstated": sum(r["first_draft_overstated"] for r in letters),
            "final_overstated": sum(r["final_overstated"] for r in letters),
            "letters_revised": sum(r["revisions"] > 0 for r in letters),
            "bullets_kept": sum(r["bullets_kept"] for r in letters),
            "bullets_dropped": sum(r["bullets_dropped"] for r in letters),
        }
    return s


# --- report --------------------------------------------------------------------


def _f(v, pct: bool = False, digits: int = 2) -> str:
    if v is None:
        return "n/a"
    return f"{v:.0%}" if pct else f"{v:.{digits}f}"


def to_markdown(results: dict, summary: dict, meta: dict) -> str:
    j, m = summary["jd"], summary["match"]
    out = [
        "# Evaluation Results",
        "",
        f"Run: {meta['date']} · model `{meta['model']}` · {j['n']} job descriptions · {m['n']} job/candidate pairs",
        "",
        "Dataset: `eval/dataset/` (fictional postings and candidates). Human scores were set by hand "
        "before running the system. Small dataset, so treat numbers as indicative, not definitive.",
        "",
        "## 1. JD parser",
        "",
        "| Metric | Score |",
        "|---|---|",
        f"| Required skills precision | {_f(j['required_precision'])} |",
        f"| Required skills recall | {_f(j['required_recall'])} |",
        f"| Required skills F1 | {_f(j['required_f1'])} |",
        f"| Nice-to-have skills F1 | {_f(j['nice_f1'])} |",
        f"| Seniority accuracy | {_f(j['seniority_acc'], pct=True)} |",
        f"| Salary exact match | {_f(j['salary_acc'], pct=True)} |",
        f"| Red-flag detection accuracy | {_f(j['red_flag_acc'], pct=True)} |",
        "",
        "<details><summary>Per job</summary>",
        "",
        "| Job | Req. F1 | Seniority | Salary | Red flags | Extracted required skills |",
        "|---|---|---|---|---|---|",
    ]
    for r in results["jd"]:
        ok = lambda b: "✓" if b else "✗"  # noqa: E731
        f1 = _f(r["required"]["f1"]) if r["required"] else "n/a"
        out.append(
            f"| {r['id']} | {f1} | {ok(r['seniority_ok'])} {r['pred_seniority']} | {ok(r['salary_ok'])} | "
            f"{ok(r['red_flag_ok'])} {len(r['red_flags'])} | {', '.join(r['pred_required'])} |"
        )
    out += ["", "</details>", ""]

    out += [
        "## 2. Match score vs human judgement",
        "",
        "Hybrid = JobPilot's score (Python formula over matched skills + experience). "
        "LLM-only = asking Gemini directly for a 0-100 score.",
        "",
        "| System | MAE ↓ | Spearman ↑ | Band accuracy ↑ |",
        "|---|---|---|---|",
    ]
    names = {"hybrid": "Hybrid (JobPilot)", "baseline": "LLM-only baseline"}
    for key, label in names.items():
        if key in m:
            r = m[key]
            out.append(f"| {label} | {_f(r['mae'], digits=1)} | {_f(r['spearman'])} | {_f(r['band_acc'], pct=True)} |")
    out += [
        "",
        "Bands: low < 40 ≤ mid < 70 ≤ high. Spearman = does it rank pairs in the same order as the human.",
        "",
        "<details><summary>Per pair</summary>",
        "",
        "| Job | Candidate | Human | Hybrid | LLM-only |",
        "|---|---|---|---|---|",
    ]
    for p in results["pairs"]:
        out.append(f"| {p['job']} | {p['candidate']} | {p['human_score']} | {p['hybrid']} | {p.get('baseline', 'n/a')} |")
    out += ["", "</details>", ""]

    if "letters" in summary:
        L = summary["letters"]
        out += [
            "## 3. Faithfulness (cover letters and bullets)",
            "",
            f"Letters written for the {L['n']} pairs scoring ≥ {LETTER_MIN_SCORE}.",
            "",
            "| Metric | Value |",
            "|---|---|",
            f"| Claims made | {L['claims']} |",
            f"| Unproven claims in first drafts | {L['first_draft_unsupported']} |",
            f"| Overstated sentences in first drafts | {L['first_draft_overstated']} |",
            f"| Overstated sentences after the check | {L['final_overstated']} (shown to the user as warnings) |",
            f"| Letters sent back for a fix | {L['letters_revised']} |",
            f"| Unproven claims after the check | {L['final_unsupported']} (shown to the user as warnings) |",
            f"| Bullet rewrites kept | {L['bullets_kept']} |",
            f"| Bullet rewrites dropped by honesty check | {L['bullets_dropped']} |",
            "",
            "Overstated sentences are found by the app's own LLM check, so treat that count as a trend, not a "
            "guarantee: it can miss some.",
            "",
        ]
    else:
        out += ["## 3. Faithfulness", "", "Not run (use `--letters`).", ""]

    out += [
        "## 4. Cost and speed",
        "",
        "| Stage | Items | LLM calls | Calls/item | Input tokens | Output tokens | Avg latency |",
        "|---|---|---|---|---|---|---|",
    ]
    for stage, c in results["cost"].items():
        out.append(
            f"| {stage} | {c['items']} | {c['calls']} | {c['calls_per_item']:.1f} | {c['input_tokens']:,} | "
            f"{c['output_tokens']:,} | {_f(c['avg_latency_s'], digits=1)}s |"
        )
    out += [
        "",
        "Latency is per call as seen by the app, including any free-tier rate-limit waits and retries.",
        "",
    ]

    if results["errors"]:
        out += ["## Errors", ""] + [f"- {e}" for e in results["errors"]] + [""]
    return "\n".join(out)


# --- main ----------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m eval.run_eval", description=__doc__.split("\n\n")[0])
    parser.add_argument("--limit", type=int, help="Only the first N jobs.")
    parser.add_argument("--letters", action="store_true", help="Also evaluate cover letters and bullets.")
    parser.add_argument("--no-baseline", action="store_true", help="Skip the LLM-only baseline.")
    parser.add_argument("--no-cache", action="store_true", help="Ignore and don't write eval/.cache.json.")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(message)s")
    jobs, candidates, pairs = load_dataset()
    if args.limit:
        jobs = jobs[: args.limit]

    client = CachedClient(get_client(), None if args.no_cache else CACHE)
    results = run_eval(jobs, candidates, pairs, client, baseline=not args.no_baseline, letters=args.letters)
    summary = summarize(results)
    meta = {"date": datetime.now().strftime("%Y-%m-%d %H:%M"), "model": client.model}

    RUN_JSON.parent.mkdir(exist_ok=True)
    RUN_JSON.write_text(json.dumps({"meta": meta, "summary": summary, **results}, indent=2), encoding="utf-8")
    RESULTS_MD.write_text(to_markdown(results, summary, meta), encoding="utf-8")

    live = sum(not r.cached for r in client.records)
    print(f"\nDone: {len(client.records)} LLM calls ({live} live, {len(client.records) - live} cached).")
    print(f"Wrote {RESULTS_MD} and {RUN_JSON}")
    if results["errors"]:
        print(f"{len(results['errors'])} error(s), re-run to retry them (cached calls are free).", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

