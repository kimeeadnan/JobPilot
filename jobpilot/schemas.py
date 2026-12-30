"""Pydantic models shared by all tools (see plan Section 6).

Every tool returns one of these models, so LLM output is always validated
before the rest of the app touches it. Field descriptions are included in the
JSON schema we send to the LLM, so they double as extraction instructions.
"""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field, model_validator

Seniority = Literal["intern", "junior", "mid", "senior", "unknown"]
Language = Literal["en", "ms", "mixed"]
ExperienceFit = Literal["below", "meets", "above"]
ApplicationStatus = Literal["saved", "applied", "interview", "rejected", "offer"]


def normalise_skill(skill: str) -> str:
    """Key for comparing skill names: ignores case, hyphens and extra spaces."""
    return " ".join(skill.lower().replace("-", " ").split())


# --- F1: Job description -----------------------------------------------------


class JobPosting(BaseModel):
    title: str = Field(description="Job title as written in the posting.")
    company: str | None = Field(default=None, description="Hiring company, if stated.")
    location: str | None = Field(default=None, description="City/country or 'Remote', if stated.")
    seniority: Seniority = Field(default="unknown", description="Level implied by title and requirements.")
    required_skills: list[str] = Field(
        default_factory=list,
        description="Must-have skills/tools, short canonical names (e.g. 'Python', 'Docker').",
    )
    nice_to_have_skills: list[str] = Field(
        default_factory=list,
        description="Preferred/bonus skills, short canonical names.",
    )
    min_years_experience: float | None = Field(
        default=None, description="Minimum years of experience required, if stated."
    )
    salary_min_myr: int | None = Field(default=None, description="Monthly minimum salary in MYR, if stated.")
    salary_max_myr: int | None = Field(default=None, description="Monthly maximum salary in MYR, if stated.")
    language: Language = Field(default="en", description="Language of the posting.")
    red_flags: list[str] = Field(
        default_factory=list,
        description="Warning signs, e.g. 'junior role asking 5 yrs exp', 'unpaid', 'vague duties'.",
    )

    @model_validator(mode="after")
    def _unique_skills(self) -> JobPosting:
        """A skill listed twice (or as both required and nice-to-have) must count once."""
        seen: set[str] = set()

        def unique(skills: list[str]) -> list[str]:
            out = []
            for s in skills:
                key = normalise_skill(s)
                if key and key not in seen:
                    seen.add(key)
                    out.append(s)
            return out

        self.required_skills = unique(self.required_skills)
        self.nice_to_have_skills = unique(self.nice_to_have_skills)
        return self


# --- F2: Resume --------------------------------------------------------------


class Project(BaseModel):
    name: str
    description: str = ""
    technologies: list[str] = Field(default_factory=list)
    link: str | None = None


class Experience(BaseModel):
    title: str
    company: str
    start: str | None = Field(default=None, description="Start date as written, e.g. 'Jan 2024'.")
    end: str | None = Field(default=None, description="End date as written, or 'Present'.")
    highlights: list[str] = Field(default_factory=list, description="Bullet points, copied faithfully.")


class Education(BaseModel):
    institution: str
    degree: str | None = None
    field: str | None = None
    graduation_year: int | None = None


class ResumeProfile(BaseModel):
    name: str
    skills: list[str] = Field(default_factory=list, description="All skills/tools mentioned anywhere.")
    projects: list[Project] = Field(default_factory=list)
    experience: list[Experience] = Field(default_factory=list)
    education: list[Education] = Field(default_factory=list)
    years_experience: float = Field(
        default=0.0, ge=0, description="Total professional experience in years (internships included)."
    )


# --- F3: Matching ------------------------------------------------------------


class SkillMatch(BaseModel):
    """One JD skill mapped to an equivalent resume skill (or None)."""

    jd_skill: str
    resume_skill: str | None = Field(
        default=None,
        description="The resume skill that means the same thing, or null if none does.",
    )


class SkillNormalisation(BaseModel):
    """LLM output for the synonym-normalisation step inside the matcher."""

    matches: list[SkillMatch]


class MatchResult(BaseModel):
    score: int = Field(ge=0, le=100)
    # None = the posting lists no skills in that category, so it is left out of the score.
    required_skill_coverage: float | None = Field(ge=0, le=1)
    nice_skill_coverage: float | None = Field(ge=0, le=1)
    experience_fit: ExperienceFit
    matched_skills: list[str]
    missing_skills: list[str]
    explanation: str


# --- F4: Gaps ----------------------------------------------------------------
#
# Python decides WHICH skills are missing (from MatchResult); the LLM only ranks
# them and suggests how to close each one.

GapImportance = Literal["required", "nice_to_have"]


class GapAdvice(BaseModel):
    skill: str = Field(description="The missing job skill, exactly as given.")
    why_it_matters: str = Field(description="One sentence: why this role needs it.")
    suggestion: str = Field(
        description="One concrete, small way to close the gap in 1-4 weeks (a mini project, a course, a cert)."
    )
    related_experience: str | None = Field(
        default=None,
        description="A skill or project ALREADY on the resume that is related and worth mentioning, or null.",
    )


class GapAdviceList(BaseModel):
    """LLM output: gaps ordered most important first."""

    gaps: list[GapAdvice]


class SkillGap(GapAdvice):
    importance: GapImportance


class GapReport(BaseModel):
    gaps: list[SkillGap] = Field(default_factory=list)


# --- F5: Cover letter --------------------------------------------------------


class Claim(BaseModel):
    claim: str = Field(description="A factual statement about the candidate that the letter makes.")
    evidence: str = Field(description="A short EXACT quote from the resume that proves the claim.")


class CoverLetterDraft(BaseModel):
    """LLM output."""

    body: str = Field(description="The full cover letter text, greeting to sign-off.")
    claims: list[Claim] = Field(description="Every factual claim about the candidate in the letter.")


class Overstatement(BaseModel):
    sentence: str = Field(description="The sentence, copied EXACTLY from the letter in its original language.")
    problem: str = Field(description="In English, under 15 words: what it says that the resume does not.")


class WordingCheck(BaseModel):
    """LLM output: sentences that say more than the resume does."""

    overstatements: list[Overstatement]


class CoverLetter(CoverLetterDraft):
    # Filled by the app, not the model.
    unsupported_claims: list[str] = Field(default_factory=list, description="Claims still unproven at the end.")
    first_draft_unsupported: int = Field(default=0, description="Unproven claims in the first draft.")
    revisions: int = Field(default=0, description="How many times the letter was sent back to fix claims.")
    overstatements: list[Overstatement] = Field(
        default_factory=list, description="Sentences that still say more than the resume does."
    )
    first_draft_overstatements: int = Field(default=0, description="Overstated sentences in the first draft.")
    wording_checked: bool = Field(default=True, description="False if the wording check itself failed.")
    missing_skills_mentioned: list[str] = Field(
        default_factory=list, description="Skills the candidate lacks that the letter text still mentions."
    )


# --- F6: Resume bullets ------------------------------------------------------


class BulletRewrite(BaseModel):
    original: str = Field(description="The resume bullet or project description being rewritten, copied exactly.")
    rewritten: str = Field(description="The improved bullet. Same facts, no new numbers, tools or results.")
    why: str = Field(description="Short reason this version fits the job better.")


class BulletSuggestions(BaseModel):
    """LLM output."""

    bullets: list[BulletRewrite]


class BulletReport(BulletSuggestions):
    dropped: int = Field(default=0, description="Rewrites rejected by the honesty check.")


# --- F11: Screening readiness ------------------------------------------------
#
# A = clearly shown with real use (work/project), B = listed but no usage shown,
# C = only related/transferable evidence, D = no evidence.

Grade = Literal["A", "B", "C", "D"]


class RequirementCheck(BaseModel):
    requirement: str
    grade: Grade
    evidence: str | None = Field(default=None, description="EXACT short quote from the resume, or null.")
    note: str = Field(default="", description="One short line: what a screener would think.")


class ScreeningDraft(BaseModel):
    """LLM output: one check per requirement, same order."""

    checks: list[RequirementCheck]


class ScreeningReport(BaseModel):
    checks: list[RequirementCheck]
    overall_grade: Grade


# --- F7: Tracker -------------------------------------------------------------


class Application(BaseModel):
    id: int | None = None
    company: str
    role: str
    score: int = Field(ge=0, le=100)
    status: ApplicationStatus = "saved"
    date_saved: date = Field(default_factory=date.today)
    date_applied: date | None = None
    updated_at: date = Field(default_factory=date.today, description="Last status change.")
    missing_skills: list[str] = Field(default_factory=list, description="From the match, for insights.")
    notes: str = ""
