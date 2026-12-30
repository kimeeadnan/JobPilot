"""Tests for jd_parser (and the structured-output retry it relies on)."""

import json

import pytest

from jobpilot.llm.client import StructuredOutputError
from jobpilot.tools.jd_parser import parse_jd, split_joined_skills
from tests.conftest import JD_TEXT, JOB_JSON, FakeClient


def test_parses_valid_json():
    client = FakeClient([JOB_JSON])
    job = parse_jd(JD_TEXT, client)

    assert job.title == "Junior AI Engineer"
    assert job.required_skills == ["Python", "Docker"]
    assert job.salary_max_myr == 5500
    assert JD_TEXT.strip() in client.prompts[0]


def test_rejects_short_text_without_calling_llm():
    client = FakeClient([])
    with pytest.raises(ValueError, match="too short"):
        parse_jd("Python dev wanted", client)
    assert client.prompts == []


def test_strips_code_fences():
    client = FakeClient(["```json\n" + json.dumps(JOB_JSON) + "\n```"])
    assert parse_jd(JD_TEXT, client).company == "Acme Sdn Bhd"


def test_retries_after_invalid_output():
    client = FakeClient(["not json", {"title": "x", "seniority": "wizard"}, JOB_JSON])
    job = parse_jd(JD_TEXT, client)

    assert job.title == "Junior AI Engineer"
    assert len(client.prompts) == 3
    assert "not json" in client.prompts[1]  # previous bad answer is sent back


def test_gives_up_after_max_retries():
    client = FakeClient(["bad"] * 3, max_retries=2)
    with pytest.raises(StructuredOutputError):
        parse_jd(JD_TEXT, client)
    assert client.usage.calls == 3


@pytest.mark.parametrize(
    "text, skill, expected",
    [
        ("Mahir PHP dan Laravel, MySQL", "PHP / Laravel", ["PHP", "Laravel"]),
        ("Solid HTML & CSS", "HTML / CSS", ["HTML", "CSS"]),
        ("Python, SQL, and Docker needed", "Python / SQL / Docker", ["Python", "SQL", "Docker"]),
        ("C++ and C# experience", "C++ / C#", ["C++", "C#"]),
        # Real choices stay one entry:
        ("PHP atau Laravel", "PHP / Laravel", ["PHP / Laravel"]),
        ("Python, SQL, or Docker", "Python / SQL / Docker", ["Python / SQL / Docker"]),
        ("One of Python and Java", "Python / Java", ["Python / Java"]),
        ("tools such as MLflow and Kubeflow", "MLflow / Kubeflow", ["MLflow / Kubeflow"]),
        ("Hands-on with LLMs / RAG", "LLMs / RAG", ["LLMs / RAG"]),
        ("Java and JavaScript", "Java / Java", ["Java / Java"]),  # not a match inside another word
    ],
)
def test_and_is_not_or(text, skill, expected):
    assert split_joined_skills([skill], text) == expected


def test_parse_jd_splits_and_removes_duplicates():
    jd = JD_TEXT + "Must know Python and Docker."
    job = parse_jd(jd, FakeClient([{**JOB_JSON, "required_skills": ["Python / Docker", "Python"]}]))
    assert job.required_skills == ["Python", "Docker"]
