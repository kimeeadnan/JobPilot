"""Tests for the agent orchestrator and the CLI `run` command."""

from jobpilot.agent.orchestrator import run
from jobpilot.cli import main
from jobpilot.schemas import ResumeProfile
from tests.conftest import JD_TEXT, JOB_JSON, RESUME_JSON, RESUME_TEXT, FakeClient

SYNONYMS = {"matches": [{"jd_skill": "PyTorch", "resume_skill": "torch"}]}
SCREENING = {"checks": [{"requirement": "Python", "grade": "A", "evidence": "RAG chatbot in Python", "note": ""}]}
GAPS = {"gaps": [{"skill": "Docker", "why_it_matters": "deploy", "suggestion": "Dockerise a project"}]}
LETTER = {"body": "Dear Hiring Manager, I built a RAG chatbot.", "claims": [{"claim": "c", "evidence": "RAG chatbot"}]}
WORDING_OK = {"overstatements": []}
BULLETS = {
    "bullets": [
        {
            "original": "Built a RAG chatbot in Python for internal HR documents",
            "rewritten": "Developed a Python RAG chatbot for HR documents",
            "why": "leads with the job's main skill",
        }
    ]
}

NO_MATCH_RESUME = ResumeProfile(name="Ali", skills=["Excel"], years_experience=0.5)


def _full_client():
    return FakeClient([JOB_JSON, RESUME_JSON, SYNONYMS, "Decent fit.", SCREENING, GAPS, LETTER, WORDING_OK, BULLETS])


def _full_client_without_resume():
    """Same as the full run, minus the resume-parse call (for callers that pass a ResumeProfile)."""
    c = _full_client()
    c.responses.pop(1)
    return c


def test_full_run(tmp_path):
    cv = tmp_path / "cv.txt"
    cv.write_text(RESUME_TEXT)
    client = _full_client()

    pack = run(JD_TEXT, cv, client)

    assert pack.match.score == 50
    assert pack.cover_letter is not None and pack.bullets is not None
    assert pack.gaps.gaps[0].skill == "Docker"
    assert client.responses == []  # every expected step ran, in order
    assert any("Match score 50" in s for s in pack.steps)


def test_low_score_skips_materials():
    resume = NO_MATCH_RESUME
    client = FakeClient([JOB_JSON, {"matches": []}, "Poor fit.", {"checks": []}, GAPS])

    pack = run(JD_TEXT, resume, client)

    assert pack.match.score < 40
    assert pack.cover_letter is None and pack.bullets is None
    assert "skipped cover letter" in pack.steps[-1]
    assert client.responses == []


def test_force_writes_materials_anyway():
    letter = {"body": "Dear Hiring Manager, I use Excel.", "claims": [{"claim": "c", "evidence": "Excel"}]}
    client = FakeClient([JOB_JSON, {"matches": []}, "Poor fit.", {"checks": []}, GAPS, letter, WORDING_OK])

    pack = run(JD_TEXT, NO_MATCH_RESUME, client, force=True)
    assert pack.match.score < 40
    assert pack.cover_letter is not None
    assert pack.bullets.bullets == []  # nothing on this resume to rewrite, so no LLM call
    assert client.responses == []


def test_cli_run_saves_report(tmp_path, capsys):
    jd = tmp_path / "jd.txt"
    jd.write_text(JD_TEXT)
    cv = tmp_path / "cv.txt"
    cv.write_text(RESUME_TEXT)
    out = tmp_path / "report.md"

    assert main(["run", str(jd), str(cv), "--out", str(out)], client=_full_client()) == 0

    report = out.read_text()
    for section in ["# Junior AI Engineer at Acme Sdn Bhd", "## Screening readiness", "## Skill gaps",
                    "## Resume bullet rewrites", "## Cover letter", "## Agent steps"]:
        assert section in report
    assert "| Python | A |" in report
    assert report in capsys.readouterr().out
