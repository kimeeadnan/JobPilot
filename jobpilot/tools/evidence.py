"""Checks that LLM "evidence" quotes really appear in the resume.

This is what backs the "never invents experience" promise: tools ask the LLM for
an exact quote for every claim, and Python verifies the quote instead of trusting it.
"""

from __future__ import annotations

import re

from pydantic import BaseModel

from jobpilot.schemas import ResumeProfile


def words(text: str) -> str:
    """Lowercase words only, so punctuation/quote/spacing differences don't matter."""
    return " ".join(re.findall(r"[a-z0-9+#]+", text.lower()))


def _strings(value) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for v in value.values() for s in _strings(v)]
    if isinstance(value, list):
        return [s for v in value for s in _strings(v)]
    if value is None:
        return []
    return [str(value)]


class ResumeEvidence:
    """Searchable view of a resume. Each field is checked separately so a quote
    can't 'match' by gluing the end of one field to the start of the next."""

    def __init__(self, resume: ResumeProfile | BaseModel) -> None:
        # Padded with spaces so "java" doesn't match inside "javascript".
        self._fields = [f" {w} " for s in _strings(resume.model_dump()) if (w := words(s))]

    def supports(self, quote: str | None) -> bool:
        q = words(quote or "")
        return bool(q) and any(f" {q} " in f for f in self._fields)


def resume_bullets(resume: ResumeProfile) -> list[str]:
    """All experience highlights and project descriptions: the text F6 may rewrite."""
    bullets = [h for e in resume.experience for h in e.highlights]
    bullets += [p.description for p in resume.projects if p.description]
    return bullets
