"""F5: tailored cover letter from real resume evidence only.

Three checks, because each misses something the others catch:
  1. The LLM lists every claim with an exact resume quote, and Python looks each quote up.
  2. A second LLM call looks for sentences that say more than the resume does. A real quote isn't
     enough: "Git" is on the resume, "I use Git daily" is not.
  3. Python scans the text for skills the candidate is missing.
If 1 or 2 finds problems, the LLM gets one chance to fix those sentences. Whatever is still wrong is
returned with the letter so the user sees it.
"""

from __future__ import annotations

from jobpilot.llm import prompts
from jobpilot.llm.client import LLMClient, LLMError, get_client
from jobpilot.schemas import (
    Claim,
    CoverLetter,
    CoverLetterDraft,
    JobPosting,
    MatchResult,
    Overstatement,
    ResumeProfile,
    WordingCheck,
)
from jobpilot.tools.evidence import ResumeEvidence, mentions, words

FIX_ATTEMPTS = 1
NO_CLAIMS = Claim(claim="The letter came without a list of claims, so none of it was checked.", evidence="")


def find_overstatements(
    letter: str, job: JobPosting, resume: ResumeProfile, client: LLMClient
) -> list[Overstatement] | None:
    """Sentences that go beyond the resume, or None if the check could not run."""
    try:
        found = client.structured(
            prompts.WORDING_CHECK_USER.format(
                resume_json=resume.model_dump_json(), job_json=job.model_dump_json(), letter=letter
            ),
            WordingCheck,
            system=prompts.WORDING_CHECK_SYSTEM,
        ).overstatements
    except LLMError:
        return None  # the letter is still useful; the user is told it wasn't checked
    text = f" {words(letter)} "
    # Only sentences really in the letter, each once.
    real = {key: o for o in found if (key := words(o.sentence)) and f" {key} " in text}
    return list(real.values())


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
    bad, stretched = unproven(draft), find_overstatements(draft.body, job, resume, client)
    first_bad, first_stretched, revisions = len(bad), len(stretched or []), 0

    for _ in range(FIX_ATTEMPTS):
        if not bad and not stretched:
            break
        problems = [f'- Not in the resume: "{c.claim}" (evidence given: "{c.evidence}")' for c in bad]
        problems += [f'- Says more than the resume: "{o.sentence}" ({o.problem})' for o in stretched or []]
        retry = prompt + "\n\n" + prompts.COVER_LETTER_RETRY.format(previous=draft.body, problems="\n".join(problems))
        try:
            draft = client.structured(retry, CoverLetterDraft, system=prompts.COVER_LETTER_SYSTEM, temperature=0.2)
        except LLMError:
            break  # keep the first draft, with its problems listed
        revisions += 1
        bad, stretched = unproven(draft), find_overstatements(draft.body, job, resume, client)

    return CoverLetter(
        body=draft.body,
        claims=draft.claims,
        unsupported_claims=[c.claim for c in bad],
        first_draft_unsupported=first_bad,
        overstatements=stretched or [],
        first_draft_overstatements=first_stretched,
        wording_checked=stretched is not None,
        revisions=revisions,
        missing_skills_mentioned=[
            s for s in match_result.missing_skills if any(mentions(draft.body, o) for o in s.split(" / "))
        ],
    )
