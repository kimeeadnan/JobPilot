"""F3: hybrid match scoring -> MatchResult.

The score is computed in Python, not by the LLM:
  1. Exact skill matching in Python (after lowercasing/trimming).
     Skills the resume names in its text but not in its skills list also count.
  2. LLM only for synonyms that exact matching missed ("torch" = "PyTorch").
     Its answers are checked against the real resume skills, so it can't invent one.
  3. Weighted formula -> score 0-100. Same inputs always give the same score.
  4. LLM writes the explanation of the already-computed score.
"""

from __future__ import annotations

from jobpilot.llm import prompts
from jobpilot.llm.client import LLMClient, LLMError, get_client
from jobpilot.schemas import (
    ExperienceFit,
    JobPosting,
    MatchResult,
    ResumeProfile,
    SkillNormalisation,
    normalise_skill,
)
from jobpilot.tools.evidence import ResumeEvidence

REQUIRED_WEIGHT = 0.6
NICE_WEIGHT = 0.2
EXPERIENCE_WEIGHT = 0.2
ABOVE_MARGIN_YEARS = 2.0  # this many years over the minimum counts as "above"
# Below this share of required skills, nice-to-have and experience points are scaled down.
# Eval finding: without it, someone missing 3 of 4 required skills still scored ~45 from
# experience and bonus skills alone, while recruiters would rate them ~25.
REQUIRED_GATE = 0.5

ALTERNATIVE_SEP = " / "  # JD parser writes "Python / JavaScript" for "either one" skills


def _options(jd_skill: str) -> list[str]:
    """'Python / JavaScript' -> ['Python', 'JavaScript']. 'CI/CD' stays one option."""
    return [o.strip() for o in jd_skill.split(ALTERNATIVE_SEP) if o.strip()]


def match_skills(
    jd_skills: list[str], resume_skills: list[str], client: LLMClient, evidence: ResumeEvidence | None = None
) -> dict[str, str | None]:
    """Map each JD skill to the resume skill that satisfies it, or None.

    `evidence` adds a search of the whole resume, for skills shown in a project or job
    ("Exposed it through a REST API") that the parser left out of the skills list."""
    resume_by_norm = {normalise_skill(s): s for s in resume_skills}

    # Step 1: exact matches in Python.
    result: dict[str, str | None] = {}
    unmatched_options: list[str] = []
    for jd_skill in jd_skills:
        hit = next((resume_by_norm[normalise_skill(o)] for o in _options(jd_skill) if normalise_skill(o) in resume_by_norm), None)
        if hit is None and evidence:
            hit = next((o for o in _options(jd_skill) if evidence.names_skill(o)), None)
        result[jd_skill] = hit
        if hit is None:
            unmatched_options += [o for o in _options(jd_skill) if o not in unmatched_options]

    if not unmatched_options or not resume_skills:
        return result

    # Step 2: LLM synonym check, only for what's left.
    normalised = client.structured(
        prompts.SKILL_NORMALISER_USER.format(
            jd_skills="\n".join(f"- {s}" for s in unmatched_options),
            resume_skills="\n".join(f"- {s}" for s in resume_skills),
        ),
        SkillNormalisation,
        system=prompts.SKILL_NORMALISER_SYSTEM,
    )
    synonyms = {
        normalise_skill(m.jd_skill): resume_by_norm[normalise_skill(m.resume_skill)]
        for m in normalised.matches
        if m.resume_skill and normalise_skill(m.resume_skill) in resume_by_norm  # guard: must be a real resume skill
    }

    for jd_skill, hit in result.items():
        if hit is None:
            result[jd_skill] = next((synonyms[k] for o in _options(jd_skill) if (k := normalise_skill(o)) in synonyms), None)
    return result


def coverage(skills: list[str], mapping: dict[str, str | None]) -> float | None:
    """Share of `skills` that are matched, or None if the posting lists none.

    None (not 1.0) matters: a posting with no listed skills must not hand out free points.
    """
    if not skills:
        return None
    return sum(mapping[s] is not None for s in skills) / len(skills)


def experience_fit(min_years: float | None, candidate_years: float) -> tuple[ExperienceFit, float]:
    """Return the fit label and a 0-1 factor used in the score."""
    if not min_years:
        return "meets", 1.0
    if candidate_years < min_years:
        return "below", candidate_years / min_years
    if candidate_years >= min_years + ABOVE_MARGIN_YEARS:
        return "above", 1.0
    return "meets", 1.0


def compute_score(required_cov: float | None, nice_cov: float | None, experience_factor: float) -> int:
    """Weighted average of the parts that exist. Missing parts are dropped and
    the remaining weights are rescaled, e.g. no required skills -> nice 50% + experience 50%.

    Required-skills gate: nice-to-have and experience only earn full points once at least
    REQUIRED_GATE of the required skills are covered; below that they scale down linearly
    (25% coverage -> half credit, 0% -> none). Bonus points can't rescue a missing core."""
    gate = 1.0 if required_cov is None else min(1.0, required_cov / REQUIRED_GATE)
    parts = [
        (REQUIRED_WEIGHT, required_cov),
        (NICE_WEIGHT, None if nice_cov is None else nice_cov * gate),
        (EXPERIENCE_WEIGHT, experience_factor * gate),
    ]
    present = [(w, v) for w, v in parts if v is not None]
    total_weight = sum(w for w, _ in present)
    return round(100 * sum(w * v for w, v in present) / total_weight)


def _pct(value: float | None) -> str:
    return "none listed in the posting" if value is None else f"{value:.0%}"


def match(
    job: JobPosting, resume: ResumeProfile, client: LLMClient | None = None, *, explain: bool = True
) -> MatchResult:
    """`explain=False` skips the explanation call (the eval only needs the score)."""
    client = client or get_client()

    mapping = match_skills(job.required_skills + job.nice_to_have_skills, resume.skills, client, ResumeEvidence(resume))
    required_cov = coverage(job.required_skills, mapping)
    nice_cov = coverage(job.nice_to_have_skills, mapping)
    fit, exp_factor = experience_fit(job.min_years_experience, resume.years_experience)
    score = compute_score(required_cov, nice_cov, exp_factor)

    matched = [s for s, hit in mapping.items() if hit is not None]
    missing = [s for s, hit in mapping.items() if hit is None]  # required skills come first

    explanation = ""
    if explain:
        try:
            explanation = client.complete(
                prompts.MATCH_EXPLAINER_USER.format(
                    title=job.title,
                    score=score,
                    required_coverage=_pct(required_cov),
                    nice_coverage=_pct(nice_cov),
                    experience_fit=fit,
                    required_years=job.min_years_experience if job.min_years_experience is not None else "not stated",
                    candidate_years=resume.years_experience,
                    matched=", ".join(matched) or "none",
                    missing=", ".join(missing) or "none",
                ),
                system=prompts.MATCH_EXPLAINER_SYSTEM,
            )
        except LLMError as err:  # the score is already computed; don't lose it over the wording
            explanation = f"(No written explanation: {err})"

    return MatchResult(
        score=score,
        required_skill_coverage=None if required_cov is None else round(required_cov, 2),
        nice_skill_coverage=None if nice_cov is None else round(nice_cov, 2),
        experience_fit=fit,
        matched_skills=matched,
        missing_skills=missing,
        explanation=explanation,
    )
