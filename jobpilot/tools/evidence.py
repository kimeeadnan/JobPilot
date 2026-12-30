"""Checks that LLM "evidence" quotes really appear in the resume.

This is what backs the "never invents experience" promise: tools ask the LLM for
an exact quote for every claim, and Python verifies the quote instead of trusting it.
"""

from __future__ import annotations

import json
import re

from pydantic import BaseModel

from jobpilot.schemas import ResumeProfile


def words(text: str) -> str:
    """Lowercase words only, so punctuation/quote/spacing differences don't matter."""
    return " ".join(re.findall(r"(?:[^\W_]|[+#])+", text.lower()))


def mentions(text: str, skill: str) -> bool:
    """Word-prefix match, so "Dockerised"/"Dockerized" count as mentioning Docker.
    Errs strict ("Java" also hits "JavaScript"). Names of 1-3 letters ("R", "Go", "AWS") must
    match as a whole word with the same case, or "R" would hit every word starting with r."""
    skill = skill.strip()
    if len(skill) <= 3:
        return re.search(rf"(?<![\w+#]){re.escape(skill)}(?![\w+#])", text) is not None
    return f" {words(skill)}" in f" {words(text)}"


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
        # Each job, project and degree as the set of its values.
        self._entries = [
            {words(v) for v in _strings(entry)}
            for section in resume.model_dump().values()
            if isinstance(section, list)
            for entry in section
            if isinstance(entry, dict)
        ]
        self._skills = {words(s) for s in getattr(resume, "skills", [])}
        # Only descriptions of work done. Employer names ("Oracle") and job titles ("Machine Learning
        # Intern") are too weak: in the eval, counting titles moved a poor match from 40 to 78.
        self._work = [
            s
            for p in getattr(resume, "projects", [])
            for s in [p.name, p.description, *p.technologies]
        ] + [s for e in getattr(resume, "experience", []) for s in e.highlights]
        # Padded with spaces so "java" doesn't match inside "javascript".
        self._fields = [f" {w} " for s in _strings(resume.model_dump()) if (w := words(s))]

    def supports(self, quote: str | None) -> bool:
        q = words(quote or "")
        if not q:
            return False
        if any(f" {q} " in f for f in self._fields):
            return True
        # The LLM sees the resume as JSON and sometimes quotes a whole entry that way. Every value
        # must come from the same entry, so a real title can't be paired with another job's company.
        try:
            entry = json.loads(quote or "")
        except ValueError:
            entry = None
        if isinstance(entry, dict):
            values = {w for v in _strings(entry) if (w := words(v))}
            return bool(values) and any(values <= e for e in self._entries)
        # "Python, SQL, and Git" quotes the skills section, which is stored as separate entries.
        items = [words(i) for i in re.split(r",|;|\band\b", quote or "")]
        items = [i for i in items if i]
        return len(items) > 1 and all(i in self._skills for i in items)

    def names_skill(self, skill: str) -> bool:
        """True if a project or job on the resume names the skill, singular or plural ("REST APIs" / "REST API").
        Case-sensitive, and never for 1-2 letter names, so "excel at" isn't Excel and "go" isn't Go."""
        skill = skill.strip()
        if len(skill) < 3:
            return False
        stem = skill[:-1] if len(skill) > 3 and skill.endswith("s") else skill
        pattern = re.compile(rf"(?<![\w+#]){re.escape(stem)}s?(?![\w+#])")
        return any(pattern.search(s) for s in self._work)


def resume_bullets(resume: ResumeProfile) -> list[str]:
    """All experience highlights and project descriptions: the text F6 may rewrite."""
    bullets = [h for e in resume.experience for h in e.highlights]
    bullets += [p.description for p in resume.projects if p.description]
    return bullets
