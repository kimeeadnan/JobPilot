"""F5: tailored cover letter from real resume evidence only.

The LLM must list every claim with an exact resume quote. Python checks each
quote; if any are fake, the LLM gets one chance to fix the letter. Claims that
are still unsupported are returned in `unsupported_claims` so the user sees them.
The letter text is also scanned for missing skills, in case the LLM left a claim off its list.
"""

from __future__ import annotations

from jobpilot.llm import prompts
from jobpilot.llm.client import LLMClient, get_client
from jobpilot.schemas import Claim, CoverLetter, CoverLetterDraft, JobPosting, MatchResult, ResumeProfile
from jobpilot.tools.evidence import ResumeEvidence, mentions

FIX_ATTEMPTS = 1
NO_CLAIMS = Claim(claim="The letter came without a list of claims, so none of it was checked.", evidence="")


def write_cover_letter(
    job: JobPosting, resume: ResumeProfile, match_result: MatchResult, client: LLMClient | None = None
) -> CoverLetter:
    client = client or get_client()
    evidence = ResumeEvidence(resume)

    def unproven(draft: CoverLetterDraft) -> list[Claim]:
        if not draft.claims:
            return [NO_CLAIMS]
        return [c for c in draft.claims if not evidence.supports(c.evidence)]

    prompt = prompts.COVER_LETTER_USER.format(
        job_json=job.model_dump_json(),
        resume_json=resume.model_dump_json(),
        missing=", ".join(match_result.missing_skills) or "none",
    )

    draft = client.structured(prompt, CoverLetterDraft, system=prompts.COVER_LETTER_SYSTEM, temperature=0.4)
    bad = unproven(draft)
    first_bad, revisions = len(bad), 0

    for _ in range(FIX_ATTEMPTS):
        if not bad:
            break
        retry = prompt + "\n\n" + prompts.COVER_LETTER_RETRY.format(
            bad_claims="\n".join(f'- "{c.claim}" (evidence given: "{c.evidence}")' for c in bad)
        )
        draft = client.structured(retry, CoverLetterDraft, system=prompts.COVER_LETTER_SYSTEM, temperature=0.2)
        revisions += 1
        bad = unproven(draft)

    return CoverLetter(
        body=draft.body,
        claims=draft.claims,
        unsupported_claims=[c.claim for c in bad],
        first_draft_unsupported=first_bad,
        revisions=revisions,
        missing_skills_mentioned=[
            s for s in match_result.missing_skills if any(mentions(draft.body, o) for o in s.split(" / "))
        ],
    )
