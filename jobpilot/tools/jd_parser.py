"""F1: job description text -> JobPosting."""

from __future__ import annotations

from jobpilot.llm import prompts
from jobpilot.llm.client import LLMClient, get_client
from jobpilot.schemas import JobPosting

MIN_JD_CHARS = 50  # anything shorter is not a real job description


def parse_jd(jd_text: str, client: LLMClient | None = None) -> JobPosting:
    """Extract structured fields from a pasted job description.

    `client` is optional so tests can pass a fake one; the app uses the default.
    """
    jd_text = jd_text.strip()
    if len(jd_text) < MIN_JD_CHARS:
        raise ValueError(f"Job description is too short ({len(jd_text)} chars). Paste the full posting.")

    client = client or get_client()
    return client.structured(
        prompts.JD_PARSER_USER.format(jd_text=jd_text),
        JobPosting,
        system=prompts.JD_PARSER_SYSTEM,
    )
