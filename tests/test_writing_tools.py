"""Tests for the Week 2 tools: evidence check, gaps, cover letter, bullets, screening."""

import pytest

from jobpilot.cli import letter_warnings
from jobpilot.schemas import BulletRewrite, JobPosting, MatchResult, RequirementCheck, ResumeProfile
from jobpilot.tools.bullets import is_honest, rewrite_bullets
from jobpilot.tools.cover_letter import write_cover_letter
from jobpilot.tools.evidence import ResumeEvidence
from jobpilot.tools.gaps import analyze_gaps
from jobpilot.tools.screening import check_screening, overall_grade
from tests.conftest import JOB_JSON, RESUME_JSON, FakeClient
from tests.test_orchestrator import WORDING_OK

BULLET = "Built a RAG chatbot in Python for internal HR documents"


@pytest.fixture
def job():
    return JobPosting(**JOB_JSON)


@pytest.fixture
def resume():
    return ResumeProfile(**RESUME_JSON)


@pytest.fixture
def match_result():
    return MatchResult(
        score=50,
        required_skill_coverage=0.5,
        nice_skill_coverage=0.5,
        experience_fit="below",
        matched_skills=["Python", "PyTorch"],
        missing_skills=["Docker", "AWS"],
        explanation="",
    )


# --- evidence ----------------------------------------------------------------


def test_evidence_ignores_case_and_punctuation(resume):
    ev = ResumeEvidence(resume)
    assert ev.supports('built a RAG chatbot in "Python"')
    assert ev.supports("Universiti Malaya")
    assert not ev.supports("Led a team of 10 engineers")
    assert not ev.supports("")
    assert not ev.supports(None)


def test_evidence_matches_whole_words_only():
    ev = ResumeEvidence(ResumeProfile(name="X", skills=["JavaScript"]))
    assert not ev.supports("Java")


# --- gaps --------------------------------------------------------------------


def test_gaps_ranked_required_first_and_llm_cannot_add(job, resume, match_result):
    client = FakeClient(
        [
            {
                "gaps": [
                    {"skill": "AWS", "why_it_matters": "cloud", "suggestion": "AWS Cloud Practitioner"},
                    {"skill": "Kubernetes", "why_it_matters": "made up", "suggestion": "x"},
                    {"skill": "Docker", "why_it_matters": "deploy", "suggestion": "Dockerise the RAG bot"},
                ]
            }
        ]
    )
    report = analyze_gaps(job, resume, match_result, client)

    assert [g.skill for g in report.gaps] == ["Docker", "AWS"]
    assert report.gaps[0].importance == "required"
    assert report.gaps[1].importance == "nice_to_have"


def test_gaps_forgotten_skill_still_listed(job, resume, match_result):
    client = FakeClient([{"gaps": [{"skill": "AWS", "why_it_matters": "", "suggestion": ""}]}])
    assert {g.skill for g in analyze_gaps(job, resume, match_result, client).gaps} == {"Docker", "AWS"}


def test_no_gaps_no_llm_call(job, resume, match_result):
    full = match_result.model_copy(update={"missing_skills": []})
    assert analyze_gaps(job, resume, full, FakeClient([])).gaps == []


# --- cover letter ------------------------------------------------------------


def _letter(evidence):
    return {"body": "Dear Hiring Manager, ...", "claims": [{"claim": "Built a chatbot", "evidence": evidence}]}


def test_cover_letter_all_claims_supported(job, resume, match_result):
    client = FakeClient([_letter("Built a RAG chatbot in Python"), WORDING_OK])
    letter = write_cover_letter(job, resume, match_result, client)

    assert letter.unsupported_claims == []
    assert letter.revisions == 0
    assert len(client.prompts) == 2  # letter + wording check
    assert "Docker, AWS" in client.prompts[0]  # told what not to claim


def test_cover_letter_fixes_fake_claim(job, resume, match_result):
    client = FakeClient([_letter("Deployed on AWS for 1M users"), WORDING_OK, _letter("RAG chatbot"), WORDING_OK])
    letter = write_cover_letter(job, resume, match_result, client)

    assert letter.unsupported_claims == []
    assert "Deployed on AWS for 1M users" in client.prompts[2]


def test_cover_letter_flags_claims_still_fake(job, resume, match_result):
    client = FakeClient([_letter("Led 10 engineers"), WORDING_OK, _letter("Led 10 engineers"), WORDING_OK])
    letter = write_cover_letter(job, resume, match_result, client)
    assert letter.unsupported_claims == ["Built a chatbot"]


DAILY = "I use Git in my daily work."


def _git_letter(sentence):
    return {"body": f"Dear Hiring Manager, {sentence} Regards, Ali", "claims": [{"claim": "Git", "evidence": "Git"}]}


def _overstated(*sentences):
    return {"overstatements": [{"sentence": s, "problem": "only listed as a skill"} for s in sentences]}


def test_overstated_sentence_is_sent_back_and_fixed(job, resume, match_result):
    """The quote "Git" is real, so only the wording check can catch this."""
    client = FakeClient([_git_letter(DAILY), _overstated(DAILY), _git_letter("I know Git."), WORDING_OK])
    letter = write_cover_letter(job, resume, match_result, client)

    assert "I know Git." in letter.body and letter.overstatements == []
    assert (letter.first_draft_overstatements, letter.revisions) == (1, 1)
    assert DAILY in client.prompts[2]


def test_overstatement_that_survives_is_shown(job, resume, match_result):
    client = FakeClient([_git_letter(DAILY), _overstated(DAILY), _git_letter(DAILY), _overstated(DAILY, DAILY)])
    letter = write_cover_letter(job, resume, match_result, client)
    assert [o.sentence for o in letter.overstatements] == [DAILY]
    assert any(DAILY in w for w in letter_warnings(letter))


def test_wording_check_cannot_invent_sentences(job, resume, match_result):
    client = FakeClient([_git_letter("I know Git."), _overstated("I led a team.")])
    letter = write_cover_letter(job, resume, match_result, client)
    assert letter.overstatements == [] and letter.revisions == 0


def test_letter_survives_a_failed_wording_check(job, resume, match_result):
    client = FakeClient([_git_letter("I know Git.")] + ["bad json"] * 3)
    letter = write_cover_letter(job, resume, match_result, client)
    assert "I know Git." in letter.body and not letter.wording_checked
    assert any("could not run" in w for w in letter_warnings(letter))


def test_failed_rewrite_keeps_first_draft_with_warning(job, resume, match_result):
    client = FakeClient([_git_letter(DAILY), _overstated(DAILY)] + ["bad json"] * 3)
    letter = write_cover_letter(job, resume, match_result, client)
    assert [o.sentence for o in letter.overstatements] == [DAILY] and letter.revisions == 0


# --- bullets -----------------------------------------------------------------


@pytest.mark.parametrize(
    "original, rewritten, ok",
    [
        (BULLET, "Developed a Python RAG chatbot answering HR policy questions", True),
        ("Invented bullet not on resume", "Something", False),
        (BULLET, "Built and Dockerised a RAG chatbot in Python", False),  # adds missing skill Docker
    ],
)
def test_is_honest(original, rewritten, ok):
    b = BulletRewrite(original=original, rewritten=rewritten, why="")
    assert is_honest(b, [BULLET], ["Docker", "AWS"]) is ok


def test_rewrite_bullets_drops_dishonest(job, resume, match_result):
    client = FakeClient(
        [
            {
                "bullets": [
                    {"original": BULLET, "rewritten": "Developed a Python RAG chatbot", "why": "a"},
                    {"original": BULLET, "rewritten": "Built a RAG chatbot on AWS", "why": "b"},
                ]
            }
        ]
    )
    out = rewrite_bullets(job, resume, match_result, client)
    assert [b.why for b in out.bullets] == ["a"]


def test_no_bullets_no_llm_call(job, match_result):
    assert rewrite_bullets(job, ResumeProfile(name="X"), match_result, FakeClient([])).bullets == []


# --- screening ---------------------------------------------------------------


def _check(req, grade, evidence=None):
    return {"requirement": req, "grade": grade, "evidence": evidence, "note": ""}


def test_screening_verifies_evidence_and_adds_experience(job, resume):
    client = FakeClient(
        [
            {
                "checks": [
                    _check("Python", "A", "Built a RAG chatbot in Python"),
                    _check("Docker", "A", "Docker expert"),  # fake quote -> capped at C
                    _check("PyTorch", "B"),  # no quote -> D
                    _check("AWS", "D"),
                ]
            }
        ]
    )
    report = check_screening(job, resume, client)
    grades = {c.requirement: c.grade for c in report.checks}

    assert grades == {"Python": "A", "Docker": "C", "PyTorch": "D", "AWS": "D", "1+ years experience": "C"}
    assert report.checks[1].evidence is None


def test_overall_grade_capped_by_required_d():
    a = RequirementCheck(requirement="x", grade="A")
    d = RequirementCheck(requirement="y", grade="D")
    assert overall_grade([a, a, a], []) == "A"
    assert overall_grade([a, a, a, a, a, d], []) == "C"  # avg is B, but a required D caps it
    assert overall_grade([a], [d, d]) == "B"  # nice-to-haves count half: (4 + 0.5 + 0.5) / 2 = 2.5
