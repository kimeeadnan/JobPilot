"""F11: screening-readiness checker.

Instead of a fake "ATS score", each requirement gets an A-D grade with a quote.
The LLM grades skills; Python then:
  - caps any grade at C if its evidence quote isn't really in the resume (D if no quote),
  - grades the years-of-experience requirement itself,
  - computes the overall grade (a D on any required skill caps the overall at C).
"""

from __future__ import annotations

from jobpilot.llm import prompts
from jobpilot.llm.client import LLMClient, get_client
from jobpilot.schemas import (
    Grade,
    JobPosting,
    RequirementCheck,
    ResumeProfile,
    ScreeningDraft,
    ScreeningReport,
    normalise_skill,
)
from jobpilot.tools.evidence import ResumeEvidence

POINTS: dict[str, int] = {"A": 4, "B": 3, "C": 2, "D": 1}
NICE_WEIGHT = 0.5  # nice-to-have requirements count half


def _letter(points: float) -> Grade:
    if points >= 3.5:
        return "A"
    if points >= 2.5:
        return "B"
    if points >= 1.5:
        return "C"
    return "D"


def _experience_check(job: JobPosting, resume: ResumeProfile) -> RequirementCheck | None:
    need = job.min_years_experience
    if not need:
        return None
    have = resume.years_experience
    grade: Grade = "A" if have >= need else "C" if have >= need / 2 else "D"
    return RequirementCheck(
        requirement=f"{need:g}+ years experience",
        grade=grade,
        evidence=None,
        note=f"Resume shows about {have:g} years.",
    )


def _verify(check: RequirementCheck, evidence: ResumeEvidence) -> RequirementCheck:
    if check.grade == "D":
        return check
    if not check.evidence:
        return check.model_copy(update={"grade": "D", "note": "No evidence quoted."})
    if not evidence.supports(check.evidence):
        grade = "C" if check.grade in ("A", "B") else check.grade
        return check.model_copy(update={"grade": grade, "evidence": None, "note": "Quoted evidence not found in resume."})
    return check


def overall_grade(required: list[RequirementCheck], nice: list[RequirementCheck]) -> Grade:
    weighted = [(1.0, c) for c in required] + [(NICE_WEIGHT, c) for c in nice]
    if not weighted:
        return "B"  # nothing to screen on
    total = sum(w for w, _ in weighted)
    grade = _letter(sum(w * POINTS[c.grade] for w, c in weighted) / total)
    if any(c.grade == "D" for c in required) and grade in ("A", "B"):
        grade = "C"
    return grade


def check_screening(job: JobPosting, resume: ResumeProfile, client: LLMClient | None = None) -> ScreeningReport:
    skills = job.required_skills + job.nice_to_have_skills
    llm_checks: dict[str, RequirementCheck] = {}

    if skills:
        client = client or get_client()
        draft = client.structured(
            prompts.SCREENING_USER.format(
                requirements="\n".join(f"- {s}" for s in skills),
                resume_json=resume.model_dump_json(),
            ),
            ScreeningDraft,
            system=prompts.SCREENING_SYSTEM,
        )
        llm_checks = {normalise_skill(c.requirement): c for c in draft.checks}

    evidence = ResumeEvidence(resume)

    def graded(skill: str) -> RequirementCheck:
        c = llm_checks.get(normalise_skill(skill)) or RequirementCheck(requirement=skill, grade="D", note="Not graded.")
        return _verify(c.model_copy(update={"requirement": skill}), evidence)

    required = [graded(s) for s in job.required_skills]
    nice = [graded(s) for s in job.nice_to_have_skills]
    exp = _experience_check(job, resume)
    if exp:
        required.append(exp)

    return ScreeningReport(checks=required + nice, overall_grade=overall_grade(required, nice))
