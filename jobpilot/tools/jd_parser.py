"""F1: job description text -> JobPosting."""

from __future__ import annotations

import re

from jobpilot.llm import prompts
from jobpilot.llm.client import LLMClient, get_client
from jobpilot.schemas import JobPosting

MIN_JD_CHARS = 50  # anything shorter is not a real job description

_AND = r"(?:\s*,?\s+(?:and|dan|serta|as\s+well\s+as)\s+|\s*[&+]\s*)"
# "one of A and B", "tools such as A and B": still a choice, even though it says "and".
_CHOICE_BEFORE = re.compile(
    r"\b(?:one of|any of|either|such as|like|e\.g\.|salah satu|seperti|contohnya)\b[^.;\n]{0,40}$", re.IGNORECASE
)


def _joined_by_and(options: list[str], jd_text: str) -> bool:
    """True if the posting itself writes these skills as "A and B" or "A, B and C"."""
    *first, last = (re.escape(o) for o in options)
    pattern = rf"(?<!\w){r'\s*,\s*'.join(first)}{_AND}{last}(?!\w)"
    return any(
        not _CHOICE_BEFORE.search(jd_text[: m.start()]) for m in re.finditer(pattern, jd_text, re.IGNORECASE)
    )


def split_joined_skills(skills: list[str], jd_text: str) -> list[str]:
    """"A / B" means "either one is enough". The LLM sometimes also writes it for "A and B",
    which would give full marks for knowing only one, so check against the posting's own words."""
    out: list[str] = []
    for skill in skills:
        options = [o.strip() for o in skill.split(" / ") if o.strip()]
        out += options if len(options) > 1 and _joined_by_and(options, jd_text) else [skill]
    return out


def parse_jd(jd_text: str, client: LLMClient | None = None) -> JobPosting:
    """Extract structured fields from a pasted job description.

    `client` is optional so tests can pass a fake one; the app uses the default.
    """
    jd_text = jd_text.strip()
    if len(jd_text) < MIN_JD_CHARS:
        raise ValueError(f"Job description is too short ({len(jd_text)} chars). Paste the full posting.")

    client = client or get_client()
    job = client.structured(
        prompts.JD_PARSER_USER.format(jd_text=jd_text),
        JobPosting,
        system=prompts.JD_PARSER_SYSTEM,
    )
    fixed = {
        "required_skills": split_joined_skills(job.required_skills, jd_text),
        "nice_to_have_skills": split_joined_skills(job.nice_to_have_skills, jd_text),
    }
    return JobPosting.model_validate(job.model_dump() | fixed)  # re-validate: removes any new duplicates
