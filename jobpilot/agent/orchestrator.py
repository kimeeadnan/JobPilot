"""F8: agent that decides which tools to call and in what order.

The decisions are explicit rules, not LLM tool-calling. That keeps every run
predictable, testable and cheap (Gemini free tier = 5 requests/min), and every
decision is written to `steps` so the user can see why something was skipped.

    parse JD -> parse resume -> match -> screening -> gaps (if any missing)
      -> score >= min_score (or force)?  yes: cover letter + bullets
                                          no:  stop, recommend not applying

Parsing and matching must succeed. Every later step is optional: if one fails (quota, network),
the error goes in `failed` and the rest of the pack is still returned.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, TypeVar

from pydantic import BaseModel, Field

from jobpilot.llm.client import LLMClient, LLMError, get_client
from jobpilot.schemas import (
    BulletReport,
    CoverLetter,
    GapReport,
    JobPosting,
    MatchResult,
    ResumeProfile,
    ScreeningReport,
)
from jobpilot.tools.bullets import rewrite_bullets
from jobpilot.tools.cover_letter import write_cover_letter
from jobpilot.tools.gaps import analyze_gaps
from jobpilot.tools.jd_parser import parse_jd
from jobpilot.tools.matcher import match
from jobpilot.tools.resume_parser import parse_resume
from jobpilot.tools.screening import check_screening

T = TypeVar("T")

DEFAULT_MIN_SCORE = 40  # below this, writing a cover letter is usually wasted effort


class ApplicationPack(BaseModel):
    job: JobPosting
    resume: ResumeProfile
    match: MatchResult
    screening: ScreeningReport | None = None
    gaps: GapReport | None = None
    cover_letter: CoverLetter | None = None
    bullets: BulletReport | None = None
    steps: list[str]
    failed: dict[str, str] = Field(default_factory=dict)  # step name -> error, for optional steps


@dataclass
class Agent:
    client: LLMClient | None = None
    min_score: int = DEFAULT_MIN_SCORE
    steps: list[str] = field(default_factory=list)
    failed: dict[str, str] = field(default_factory=dict)
    on_step: Callable[[str], None] | None = None  # live progress, e.g. for the web UI

    def _log(self, msg: str) -> None:
        self.steps.append(msg)
        if self.on_step:
            self.on_step(msg)

    def _try(self, name: str, step: Callable[[], T]) -> T | None:
        try:
            return step()
        except LLMError as err:
            self.failed[name] = str(err)
            self._log(f"FAILED {name}: {err}")
            return None

    def run(self, jd_text: str, resume: str | Path | ResumeProfile, *, force: bool = False) -> ApplicationPack:
        client = self.client or get_client()
        self.steps = []
        self.failed = {}

        job = parse_jd(jd_text, client)
        self._log(f"Parsed JD: {job.title} at {job.company or 'unknown company'}.")
        if job.red_flags:
            self._log(f"Red flags in posting: {'; '.join(job.red_flags)}.")

        if not isinstance(resume, ResumeProfile):
            resume = parse_resume(resume, client)
            self._log(f"Parsed resume: {resume.name}, {len(resume.skills)} skills.")

        result = match(job, resume, client)
        self._log(f"Match score {result.score}/100 ({len(result.missing_skills)} missing skills).")

        screening = self._try("screening", lambda: check_screening(job, resume, client))
        if screening:
            self._log(f"Screening grade {screening.overall_grade}.")

        if result.missing_skills:
            gaps = self._try("skill gaps", lambda: analyze_gaps(job, resume, result, client))
            if gaps:
                self._log(f"Ranked {len(gaps.gaps)} skill gaps.")
        else:
            gaps = GapReport()
            self._log("No missing skills, skipped gap analysis.")

        letter = bullets = None
        if result.score >= self.min_score or force:
            if force and result.score < self.min_score:
                self._log(f"Score below {self.min_score}, but --force given: writing materials anyway.")
            letter = self._try("cover letter", lambda: write_cover_letter(job, resume, result, client))
            if letter:
                flagged = len(letter.unsupported_claims) + len(letter.overstatements)
                self._log("Wrote cover letter" + (f" ({flagged} sentences to check)." if flagged else "."))
            bullets = self._try("resume bullets", lambda: rewrite_bullets(job, resume, result, client))
            if bullets:
                self._log(f"Suggested {len(bullets.bullets)} bullet rewrites.")
        else:
            self._log(
                f"Score {result.score} < {self.min_score}: skipped cover letter and bullets. "
                "Probably not worth applying; close the top gaps first (or use --force)."
            )

        return ApplicationPack(
            job=job,
            resume=resume,
            match=result,
            screening=screening,
            gaps=gaps,
            cover_letter=letter,
            bullets=bullets,
            steps=self.steps,
            failed=self.failed,
        )


def run(
    jd_text: str,
    resume: str | Path | ResumeProfile,
    client: LLMClient | None = None,
    *,
    min_score: int = DEFAULT_MIN_SCORE,
    force: bool = False,
) -> ApplicationPack:
    return Agent(client=client, min_score=min_score).run(jd_text, resume, force=force)
