"""Regression tests for failures seen (or possible) in real use: network, quota, bad files, sloppy LLM output."""

import httpx2 as httpx  # the HTTP library google-genai uses
import pytest
from google.genai import errors

from jobpilot.agent.orchestrator import run
from jobpilot.cli import format_pack, main
from jobpilot.config import ConfigError, get_settings
from jobpilot.llm import client as client_module
from jobpilot.llm.client import GeminiClient, LLMError
from jobpilot.schemas import Application, BulletRewrite, JobPosting, MatchResult, ResumeProfile
from jobpilot.tools.bullets import is_honest
from jobpilot.tools.cover_letter import write_cover_letter
from jobpilot.tools.evidence import ResumeEvidence, mentions
from jobpilot.tools.gaps import analyze_gaps
from jobpilot.tools.matcher import match
from jobpilot.tools.resume_parser import extract_text
from jobpilot.tools.screening import check_screening
from jobpilot.tracker.db import Tracker
from tests.conftest import JD_TEXT, JOB_JSON, RESUME_JSON, RESUME_TEXT, FakeClient
from tests.test_orchestrator import SYNONYMS, WORDING_OK

RESUME = ResumeProfile(**RESUME_JSON)


# --- Gemini client -------------------------------------------------------------


class _Reply:
    text = "ok"
    usage_metadata = None


def _api_error(code, message="boom"):
    return errors.APIError(code, {"error": {"code": code, "message": message, "status": "X"}})


@pytest.fixture
def gemini(monkeypatch):
    """A real GeminiClient whose network layer plays back a list of outcomes. Sleeps are recorded, not slept."""
    sleeps = []
    monkeypatch.setattr(client_module.time, "sleep", sleeps.append)
    c = GeminiClient("key", "some-model")

    def play(*outcomes):
        queue = list(outcomes)

        def generate_content(**_):
            item = queue.pop(0)
            if isinstance(item, Exception):
                raise item
            return item

        monkeypatch.setattr(c._client.models, "generate_content", generate_content)
        return c

    play.sleeps = sleeps
    return play


def test_requests_have_a_timeout():
    assert GeminiClient("key", "m")._client._api_client._http_options.timeout == 120_000


@pytest.mark.parametrize("code", [429, 500, 502, 503, 504])
def test_temporary_errors_are_retried(gemini, code):
    assert gemini(_api_error(code), _Reply()).complete("hi") == "ok"
    assert len(gemini.sleeps) == 1


def test_network_error_retried_once_then_clean_error(gemini):
    assert gemini(httpx.ConnectError("x"), _Reply()).complete("hi") == "ok"
    with pytest.raises(LLMError, match="internet connection"):
        gemini(httpx.ReadTimeout("x"), httpx.ReadTimeout("x")).complete("hi")


@pytest.mark.parametrize(
    "err, expected",
    [
        (_api_error(400, "API key not valid."), "rejected the API key"),
        (_api_error(403), "rejected the API key"),
        (_api_error(404), "some-model"),
        (_api_error(429, "Quota exceeded: GenerateRequestsPerDayPerProject. Please retry in 5s"), "quota used up"),
        (_api_error(429, "Please retry in 3000s"), "quota used up"),
    ],
)
def test_permanent_errors_fail_at_once_with_clear_message(gemini, err, expected):
    with pytest.raises(LLMError, match=expected):
        gemini(err).complete("hi")
    assert gemini.sleeps == []


def test_programming_errors_are_not_hidden(gemini):
    with pytest.raises(TypeError):
        gemini(TypeError("bug")).complete("hi")


def test_empty_answer_is_an_error():
    with pytest.raises(LLMError, match="empty"):
        FakeClient(["  "]).complete("hi")


# --- one failed step must not lose the run ---------------------------------------


class FlakyClient(FakeClient):
    """Raises LLMError wherever the canned response is None."""

    def _generate(self, prompt, **kw):
        if self.responses and self.responses[0] is None:
            self.responses.pop(0)
            raise LLMError("quota used up")
        return super()._generate(prompt, **kw)


def test_optional_steps_can_all_fail():
    # JD and synonyms work; explanation, screening, gaps, letter and bullets all fail.
    pack = run(JD_TEXT, RESUME, FlakyClient([JOB_JSON, SYNONYMS, None, None, None, None, None]))

    assert pack.match.score == 50
    assert "quota used up" in pack.match.explanation
    assert set(pack.failed) == {"screening", "skill gaps", "cover letter", "resume bullets"}
    report = format_pack(pack)
    assert "INCOMPLETE" in report and "**Screening grade:** n/a" in report


def test_parse_failure_still_stops_the_run():
    with pytest.raises(LLMError):
        run(JD_TEXT, RESUME, FlakyClient([None]))


def test_cli_shows_llm_error_without_traceback(tmp_path, capsys):
    jd = tmp_path / "jd.txt"
    jd.write_text(JD_TEXT)
    assert main(["parse-jd", str(jd)], client=FlakyClient([None])) == 1
    assert "Error: quota used up" in capsys.readouterr().err


# --- files -----------------------------------------------------------------------


def test_damaged_pdf_is_clean_error(tmp_path):
    bad = tmp_path / "cv.pdf"
    bad.write_bytes(b"not a pdf at all")
    with pytest.raises(ValueError, match="damaged or password-protected"):
        extract_text(bad)


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "cp1252"])
def test_text_encodings(tmp_path, encoding):
    cv = tmp_path / "cv.txt"
    cv.write_bytes((RESUME_TEXT + "Café – résumé").encode(encoding))
    text = extract_text(cv)
    assert text.startswith("Ali bin Abu") and "Café – résumé" in text


# --- config ----------------------------------------------------------------------


@pytest.fixture
def fresh_settings(monkeypatch):
    get_settings.cache_clear()
    yield monkeypatch
    get_settings.cache_clear()


def test_placeholder_key_counts_as_unset(fresh_settings):
    fresh_settings.setenv("GEMINI_API_KEY", "your-gemini-key-here")
    assert get_settings().gemini_api_key is None


@pytest.mark.parametrize("value", ["two", "-1"])
def test_bad_retry_setting_is_clean_error(fresh_settings, value):
    fresh_settings.setenv("LLM_MAX_RETRIES", value)
    with pytest.raises(ConfigError, match="LLM_MAX_RETRIES"):
        get_settings()


# --- matching ----------------------------------------------------------------------


def test_duplicate_skills_count_once():
    job = JobPosting(title="x", required_skills=["Python", "python ", ""], nice_to_have_skills=["PYTHON", "AWS"])
    assert (job.required_skills, job.nice_to_have_skills) == (["Python"], ["AWS"])


def test_skill_shown_in_work_but_not_in_skills_list_counts():
    """Live run: screening gave REST APIs an A while the matcher called it missing."""
    resume = ResumeProfile(
        name="Ali", skills=["Python"],
        experience=[{"title": "Kafka Intern", "company": "Oracle", "highlights": ["Exposed it through a FastAPI REST API."]}],
    )
    job = JobPosting(title="x", required_skills=["Python", "REST APIs"])
    assert match(job, resume, FakeClient([]), explain=False).missing_skills == []

    ev = ResumeEvidence(resume)
    assert not ev.names_skill("Oracle")  # an employer, not a skill
    assert not ev.names_skill("Kafka")  # a title alone is not proof
    assert not ev.names_skill("API Gateway")


def test_common_words_are_not_skills():
    ev = ResumeEvidence(ResumeProfile(name="A", projects=[{"name": "P", "description": "I excel at JavaScript, go fast"}]))
    assert not any(ev.names_skill(s) for s in ["Excel", "Java", "Go", "R"])


def test_llm_changing_case_of_skill_names_is_tolerated():
    job = JobPosting(**JOB_JSON)
    m = match(job, RESUME, FakeClient([{"matches": [{"jd_skill": "pytorch", "resume_skill": "Torch"}]}]), explain=False)
    assert "PyTorch" in m.matched_skills

    gaps = analyze_gaps(job, RESUME, m, FakeClient(
        [{"gaps": [{"skill": "docker", "why_it_matters": "w", "suggestion": "do it"}]}]))
    assert (gaps.gaps[0].skill, gaps.gaps[0].suggestion) == ("Docker", "do it")

    report = check_screening(job, RESUME, FakeClient(
        [{"checks": [{"requirement": "python", "grade": "A", "evidence": "chatbot in Python"}]}]))
    assert (report.checks[0].requirement, report.checks[0].grade) == ("Python", "A")


# --- honesty -------------------------------------------------------------------------


def test_quoting_several_listed_skills_is_valid_evidence():
    ev = ResumeEvidence(RESUME)  # skills: Python, torch, SQL, Git
    assert ev.supports("Python, SQL, and Git")
    assert not ev.supports("Python, SQL, Docker")


def test_resume_entry_quoted_as_json_is_valid_evidence():
    ev = ResumeEvidence(RESUME)
    assert ev.supports('{"title": "AI Intern", "company": "Foo Corp", "start": "Jun 2024", "link": null}')
    assert not ev.supports('{"title": "AI Intern", "company": "Google"}')
    assert not ev.supports('{"title": "AI Intern", "company": "Universiti Malaya"}')  # mixes two entries
    assert not ev.supports("{}")


def test_bullet_with_invented_number_is_dropped():
    def honest(new, old="Built a chatbot for 50 users"):
        return is_honest(BulletRewrite(original=old, rewritten=new, why=""), [old], [])

    assert honest("Developed a chatbot serving 50 users")
    assert not honest("Developed a chatbot, cutting tickets by 40%")


def test_short_skill_names_need_a_whole_word():
    assert not mentions("Ran reports", "R")
    assert mentions("Analysed data in R.", "R")
    assert mentions("Deployed on AWS", "AWS")
    assert mentions("Dockerised it", "Docker")


@pytest.fixture
def missing_docker():
    return MatchResult(score=50, required_skill_coverage=0.5, nice_skill_coverage=None, experience_fit="meets",
                       matched_skills=[], missing_skills=["Docker"], explanation="")


def test_letter_mentioning_a_missing_skill_is_flagged(missing_docker):
    letter = {"body": "I deploy with Docker daily.", "claims": [{"claim": "c", "evidence": "RAG chatbot"}]}
    out = write_cover_letter(JobPosting(**JOB_JSON), RESUME, missing_docker, FakeClient([letter, WORDING_OK]))
    assert out.unsupported_claims == [] and out.missing_skills_mentioned == ["Docker"]


def test_letter_without_claims_is_not_treated_as_verified(missing_docker):
    empty = {"body": "Hello.", "claims": []}
    out = write_cover_letter(JobPosting(**JOB_JSON), RESUME, missing_docker, FakeClient([empty, WORDING_OK, empty, WORDING_OK]))
    assert out.revisions == 1 and len(out.unsupported_claims) == 1


# --- tracker --------------------------------------------------------------------------


def test_moving_back_to_saved_clears_date_applied():
    t = Tracker(":memory:")
    a = t.add(Application(company="A", role="B", score=1, status="applied"))
    assert t.set_status(a.id, "saved").date_applied is None
