"""Tests for the eval: metrics, the LLM cache, the dataset files, and a full fake run."""

import pytest

from eval.cache import CachedClient
from eval.metrics import band, mae, skill_prf, spearman
from eval.run_eval import load_dataset, run_eval, summarize, to_markdown
from jobpilot.schemas import JobPosting, ResumeProfile
from tests.conftest import JD_TEXT, JOB_JSON, RESUME_JSON, FakeClient

# --- metrics -----------------------------------------------------------------


def test_skill_prf_with_aliases_and_alternatives():
    gold = ["Python", ["PostgreSQL", "Postgres"], ["Power BI / Tableau"]]
    pred = ["python", "Postgres", "Tableau / Power BI", "Kubernetes"]
    r = skill_prf(pred, gold)
    assert r["precision"] == 0.75
    assert r["recall"] == 1.0


def test_skill_prf_normalises_punctuation_and_counts_each_gold_once():
    r = skill_prf(["NodeJS", "Node.js"], ["Node.js"])
    assert r["recall"] == 1.0
    assert r["precision"] == 0.5  # second copy is a duplicate, not a second hit


def test_skill_prf_empty():
    assert skill_prf([], []) is None
    assert skill_prf(["Python"], [])["precision"] == 0.0


def test_spearman_and_mae():
    assert spearman([1, 2, 3], [10, 20, 30]) == pytest.approx(1.0)
    assert spearman([1, 2, 3], [30, 20, 10]) == pytest.approx(-1.0)
    assert spearman([1, 1, 2], [5, 5, 9]) == pytest.approx(1.0)  # ties
    assert spearman([5, 5], [1, 2]) is None  # no variance
    assert mae([50, 70], [40, 90]) == 15


def test_band():
    assert [band(s) for s in (0, 39, 40, 69, 70, 100)] == ["low", "low", "mid", "mid", "high", "high"]


# --- cache -------------------------------------------------------------------


def test_cached_client_replays_and_persists(tmp_path):
    path = tmp_path / "cache.json"
    first = CachedClient(FakeClient(["hello"]), path)
    assert first.complete("hi") == "hello"
    assert [r.cached for r in first.records] == [False]

    second = CachedClient(FakeClient([]), path)  # fake has no answers: must come from disk
    assert second.complete("hi") == "hello"
    assert [r.cached for r in second.records] == [True]
    assert second.records[0].input_tokens == 10  # original token counts kept

    with pytest.raises(AssertionError):
        second.complete("different prompt")


# --- dataset -----------------------------------------------------------------


def test_dataset_is_consistent():
    jobs, candidates, pairs = load_dataset()
    ids = {j["id"] for j in jobs}
    assert len(ids) == len(jobs)
    for j in jobs:
        g = j["gold"]
        JobPosting(title=g["title"], seniority=g["seniority"])  # valid literal values
        assert isinstance(g["has_red_flags"], bool)
        assert len(j["jd_text"]) >= 50
    for p in pairs:
        assert p["job"] in ids and p["candidate"] in candidates
        assert 0 <= p["human_score"] <= 100
    assert len({(p["job"], p["candidate"]) for p in pairs}) == len(pairs)


# --- full run with a fake LLM ------------------------------------------------


def test_run_eval_end_to_end():
    jobs = [
        {
            "id": "j",
            "jd_text": JD_TEXT,
            "gold": {
                "title": "Junior AI Engineer",
                "seniority": "junior",
                "required_skills": ["Python", "Docker"],
                "nice_to_have_skills": ["PyTorch", ["AWS", "Amazon Web Services"]],
                "salary_min_myr": 4000,
                "salary_max_myr": 5500,
                "has_red_flags": False,
            },
        }
    ]
    candidates = {"c": ResumeProfile(**RESUME_JSON)}
    pairs = [{"job": "j", "candidate": "c", "human_score": 55}]
    fake = FakeClient(
        [
            JOB_JSON,  # parse JD
            {"matches": [{"jd_skill": "PyTorch", "resume_skill": "torch"}]},  # synonyms (no explainer call)
            {"score": 70, "reason": "ok"},  # baseline
            {"body": "Dear...", "claims": [{"claim": "c", "evidence": "Fake award"}]},  # letter, bad claim
            {"overstatements": []},  # wording check
            {"body": "Dear...", "claims": [{"claim": "c", "evidence": "RAG chatbot"}]},  # fixed
            {"overstatements": []},  # wording check
            {
                "bullets": [
                    {"original": "Built a RAG chatbot in Python for internal HR documents",
                     "rewritten": "Developed a Python RAG chatbot", "why": "a"},
                    {"original": "Built a RAG chatbot in Python for internal HR documents",
                     "rewritten": "Built a RAG chatbot on AWS", "why": "b"},
                ]
            },
        ]
    )
    client = CachedClient(fake, None)

    results = run_eval(jobs, candidates, pairs, client, letters=True)
    summary = summarize(results)

    assert results["errors"] == []
    assert fake.responses == []  # every call happened, none extra
    assert summary["jd"]["required_f1"] == 1.0
    assert summary["jd"]["salary_acc"] == 1.0
    assert results["pairs"][0]["hybrid"] == 50
    assert summary["match"]["hybrid"]["mae"] == 5
    assert summary["match"]["baseline"]["mae"] == 15
    assert summary["letters"]["first_draft_unsupported"] == 1
    assert summary["letters"]["final_unsupported"] == 0
    assert summary["letters"]["bullets_dropped"] == 1
    assert results["cost"]["match"]["calls"] == 1

    md = to_markdown(results, summary, {"date": "2026-12-11", "model": "fake"})
    for heading in ["## 1. JD parser", "## 2. Match score", "## 3. Faithfulness", "## 4. Cost and speed"]:
        assert heading in md
    assert "| Hybrid (JobPilot) | 5.0 |" in md


def test_run_eval_records_errors_and_continues():
    jobs = [{"id": "j", "jd_text": "too short", "gold": {}}]
    results = run_eval(jobs, {}, [], CachedClient(FakeClient([]), None))
    assert len(results["errors"]) == 1 and "too short" in results["errors"][0]
