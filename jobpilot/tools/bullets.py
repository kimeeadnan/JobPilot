"""F6: 3-5 rewritten resume bullets using only true facts.

Guards (in Python, not trusted to the LLM):
  - `original` must be a real bullet from the resume.
  - The rewrite may not introduce a job skill the candidate is missing.
"""

from __future__ import annotations

from jobpilot.llm import prompts
from jobpilot.llm.client import LLMClient, get_client
from jobpilot.schemas import BulletReport, BulletRewrite, BulletSuggestions, JobPosting, MatchResult, ResumeProfile
from jobpilot.tools.evidence import words, resume_bullets

MAX_BULLETS = 5


def _mentions(text: str, skill: str) -> bool:
    """Word-prefix match, so "Dockerised"/"Dockerized" count as mentioning Docker.
    Errs strict ("Java" also hits "JavaScript"): dropping a good bullet beats keeping a false one."""
    return f" {words(skill)}" in f" {words(text)}"


def is_honest(b: BulletRewrite, real_bullets: list[str], missing_skills: list[str]) -> bool:
    if words(b.original) not in {words(x) for x in real_bullets}:
        return False
    for skill in missing_skills:
        for option in skill.split(" / "):
            if _mentions(b.rewritten, option) and not _mentions(b.original, option):
                return False  # claims a skill the candidate doesn't have
    return True


def rewrite_bullets(
    job: JobPosting, resume: ResumeProfile, match_result: MatchResult, client: LLMClient | None = None
) -> BulletReport:
    real = resume_bullets(resume)
    if not real:
        return BulletReport(bullets=[])

    client = client or get_client()
    out = client.structured(
        prompts.BULLETS_USER.format(
            job_skills=", ".join(job.required_skills + job.nice_to_have_skills) or "none listed",
            bullets="\n".join(f"- {b}" for b in real),
        ),
        BulletSuggestions,
        system=prompts.BULLETS_SYSTEM,
        temperature=0.3,
    )
    honest = [b for b in out.bullets if is_honest(b, real, match_result.missing_skills)]
    return BulletReport(bullets=honest[:MAX_BULLETS], dropped=len(out.bullets) - len(honest))
