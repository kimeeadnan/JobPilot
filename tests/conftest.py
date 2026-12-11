"""Shared test fixtures: a fake LLM client so tests never hit the real API."""

from __future__ import annotations

import json

import pytest

from jobpilot.llm.client import LLMClient, LLMResponse


class FakeClient(LLMClient):
    """Returns canned responses in order and records every prompt it was sent."""

    def __init__(self, responses: list[str | dict] | None = None, max_retries: int = 2) -> None:
        super().__init__(model="fake", max_retries=max_retries)
        self.responses = [json.dumps(r) if isinstance(r, dict) else r for r in (responses or [])]
        self.prompts: list[str] = []

    def _generate(self, prompt, *, system, json_mode, temperature):
        self.prompts.append(prompt)
        if not self.responses:
            raise AssertionError(f"FakeClient got an unexpected call:\n{prompt[:300]}")
        return LLMResponse(text=self.responses.pop(0), input_tokens=10, output_tokens=5)


@pytest.fixture
def fake_client():
    return FakeClient


JD_TEXT = """\
Junior AI Engineer at Acme Sdn Bhd, Kuala Lumpur.
Requirements: Python, Docker, 1+ years experience. Nice to have: PyTorch, AWS.
Salary RM4000 - RM5500 per month.
"""

JOB_JSON = {
    "title": "Junior AI Engineer",
    "company": "Acme Sdn Bhd",
    "location": "Kuala Lumpur",
    "seniority": "junior",
    "required_skills": ["Python", "Docker"],
    "nice_to_have_skills": ["PyTorch", "AWS"],
    "min_years_experience": 1,
    "salary_min_myr": 4000,
    "salary_max_myr": 5500,
    "language": "en",
    "red_flags": [],
}

RESUME_TEXT = """\
Ali bin Abu
Skills: Python, torch, SQL, Git
Experience: AI Intern, Foo Corp, Jun 2024 - Dec 2024. Built a RAG chatbot in Python.
Education: BSc Computer Science, Universiti Malaya, 2025.
"""

RESUME_JSON = {
    "name": "Ali bin Abu",
    "skills": ["Python", "torch", "SQL", "Git"],
    "projects": [
        {"name": "Resume Bot", "description": "Telegram bot that answers questions about my resume", "technologies": ["Python"]}
    ],
    "experience": [
        {
            "title": "AI Intern",
            "company": "Foo Corp",
            "start": "Jun 2024",
            "end": "Dec 2024",
            "highlights": ["Built a RAG chatbot in Python for internal HR documents"],
        }
    ],
    "education": [{"institution": "Universiti Malaya", "degree": "BSc", "field": "Computer Science"}],
    "years_experience": 0.5,
}
