"""Tests for matcher: the score math is pure Python, so most tests need no LLM."""

import pytest

from jobpilot.schemas import JobPosting, ResumeProfile
from jobpilot.tools.matcher import (
    _options,
    compute_score,
    coverage,
    experience_fit,
    match,
    match_skills,
)
from tests.conftest import JOB_JSON, RESUME_JSON, FakeClient

# --- pure helpers ------------------------------------------------------------


def test_options_splits_alternatives_but_not_cicd():
    assert _options("Python / JavaScript") == ["Python", "JavaScript"]
    assert _options("CI/CD") == ["CI/CD"]


def test_coverage():
    mapping = {"A": "a", "B": None, "C": "c", "D": None}
    assert coverage(["A", "B", "C", "D"], mapping) == 0.5
    assert coverage([], mapping) is None


@pytest.mark.parametrize(
    "min_years, have, expected",
    [
        (None, 0, ("meets", 1.0)),
        (0, 0, ("meets", 1.0)),
        (2, 1, ("below", 0.5)),
        (2, 2, ("meets", 1.0)),
        (2, 4, ("above", 1.0)),
    ],
)
def test_experience_fit(min_years, have, expected):
    assert experience_fit(min_years, have) == expected


def test_compute_score_full_and_rescaled():
    assert compute_score(1.0, 1.0, 1.0) == 100
    assert compute_score(0.5, 0.0, 1.0) == 50  # 0.6*0.5 + 0 + 0.2
    # No required skills listed: nice and experience share the weight 50/50.
    assert compute_score(None, 0.0, 1.0) == 50
    assert compute_score(None, None, 1.0) == 100


def test_required_gate_scales_bonus_points():
    # At or above half the required skills: no change.
    assert compute_score(0.5, 1.0, 1.0) == 70  # 0.6*0.5 + 0.2 + 0.2
    # 1 of 4 required: nice/experience get half credit -> 0.15 + 0.5*(0.2 + 0.2) = 0.35 (was 55).
    assert compute_score(0.25, 1.0, 1.0) == 35
    # No required skills covered: bonus points can't carry the score.
    assert compute_score(0.0, 1.0, 1.0) == 0


# --- skill matching ----------------------------------------------------------


def test_exact_matches_skip_llm():
    client = FakeClient([])  # any LLM call would fail the test
    mapping = match_skills(["python", "Machine-Learning"], ["Python", "machine learning"], client)
    assert mapping == {"python": "Python", "Machine-Learning": "machine learning"}
    assert client.prompts == []


def test_alternative_satisfied_by_either_option():
    mapping = match_skills(["Java / Python"], ["Python"], FakeClient([]))
    assert mapping == {"Java / Python": "Python"}


def test_llm_synonyms_fill_gaps():
    client = FakeClient([{"matches": [{"jd_skill": "PyTorch", "resume_skill": "torch"}]}])
    mapping = match_skills(["Python", "PyTorch"], ["Python", "torch"], client)

    assert mapping == {"Python": "Python", "PyTorch": "torch"}
    assert "- PyTorch" in client.prompts[0]
    assert "- Python\n" not in client.prompts[0].split("Resume")[0]  # exact hits not re-asked


def test_llm_cannot_invent_resume_skills():
    client = FakeClient([{"matches": [{"jd_skill": "AWS", "resume_skill": "Amazon Web Services"}]}])
    mapping = match_skills(["AWS"], ["Python"], client)
    assert mapping == {"AWS": None}


def test_no_resume_skills_skips_llm():
    assert match_skills(["Python"], [], FakeClient([])) == {"Python": None}


# --- full match --------------------------------------------------------------


def test_match_end_to_end():
    job = JobPosting(**JOB_JSON)
    resume = ResumeProfile(**RESUME_JSON)
    client = FakeClient(
        [
            {"matches": [{"jd_skill": "PyTorch", "resume_skill": "torch"}, {"jd_skill": "Docker"}]},
            "Good fit on Python, missing Docker.",
        ]
    )
    result = match(job, resume, client)

    # required 1/2, nice 1/2, experience 0.5/1 -> 0.6*0.5 + 0.2*0.5 + 0.2*0.5 = 0.5
    assert result.score == 50
    assert result.required_skill_coverage == 0.5
    assert result.nice_skill_coverage == 0.5
    assert result.experience_fit == "below"
    assert result.matched_skills == ["Python", "PyTorch"]
    assert result.missing_skills == ["Docker", "AWS"]
    assert result.explanation == "Good fit on Python, missing Docker."
    assert "Docker, AWS" in client.prompts[1]  # explainer is told what's missing


def test_match_is_deterministic():
    job = JobPosting(**JOB_JSON)
    resume = ResumeProfile(**RESUME_JSON)
    responses = [{"matches": []}, "x"]
    assert match(job, resume, FakeClient(list(responses))).score == match(job, resume, FakeClient(list(responses))).score
