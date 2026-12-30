"""F4: ranked skill gaps with suggestions.

Python decides which skills are missing (from the match result); the LLM only
ranks them and suggests how to close each. Required gaps always come first.
"""

from __future__ import annotations

from jobpilot.llm import prompts
from jobpilot.llm.client import LLMClient, get_client
from jobpilot.schemas import (
    GapAdviceList,
    GapReport,
    JobPosting,
    MatchResult,
    ResumeProfile,
    SkillGap,
    normalise_skill,
)


def analyze_gaps(
    job: JobPosting, resume: ResumeProfile, match_result: MatchResult, client: LLMClient | None = None
) -> GapReport:
    missing = match_result.missing_skills
    if not missing:
        return GapReport()  # nothing to do, no LLM call

    required = [s for s in missing if s in job.required_skills]
    nice = [s for s in missing if s not in required]

    client = client or get_client()
    advice = client.structured(
        prompts.GAPS_USER.format(
            title=job.title,
            required="\n".join(f"- {s}" for s in required) or "none",
            nice="\n".join(f"- {s}" for s in nice) or "none",
            resume_json=resume.model_dump_json(),
        ),
        GapAdviceList,
        system=prompts.GAPS_SYSTEM,
    )

    # Keep only real missing skills (the LLM can't add gaps), in the LLM's ranking.
    # Compared by normalised name, so "docker" for "Docker" isn't thrown away.
    real = {normalise_skill(s): s for s in missing}
    by_skill = {real[k]: a for a in advice.gaps if (k := normalise_skill(a.skill)) in real}
    ranked = list(by_skill) + [s for s in missing if s not in by_skill]  # anything it forgot goes last

    gaps = []
    for skill in ranked:
        a = by_skill.get(skill)
        gaps.append(
            SkillGap(
                skill=skill,
                importance="required" if skill in required else "nice_to_have",
                why_it_matters=a.why_it_matters if a else "",
                suggestion=a.suggestion if a else "",
                related_experience=a.related_experience if a else None,
            )
        )
    gaps.sort(key=lambda g: g.importance != "required")  # stable: keeps LLM order within each group
    return GapReport(gaps=gaps)
