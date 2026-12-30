"""Smoke tests for the Streamlit app, run headless with AppTest (no browser, no real LLM)."""

from pathlib import Path

import pytest

pytest.importorskip("streamlit")

import streamlit as st  # noqa: E402
from streamlit.testing.v1 import AppTest  # noqa: E402

from jobpilot.config import get_settings  # noqa: E402
from jobpilot.schemas import Application  # noqa: E402
from jobpilot.tracker.db import Tracker  # noqa: E402
from tests.test_orchestrator import _full_client  # noqa: E402
from tests.conftest import JD_TEXT, RESUME_JSON  # noqa: E402

TIMEOUT = 30
APP = str(Path(__file__).resolve().parent.parent / "app.py")


@pytest.fixture
def app_env(tmp_path, monkeypatch):
    db = tmp_path / "app.db"
    monkeypatch.setenv("JOBPILOT_DB", str(db))
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    get_settings.cache_clear()
    st.cache_resource.clear()
    yield db
    get_settings.cache_clear()
    st.cache_resource.clear()


def test_renders_without_resume(app_env):
    at = AppTest.from_file(APP, default_timeout=TIMEOUT).run()
    assert not at.exception
    assert [t.label for t in at.tabs][:3] == ["Analyze a job", "Tracker", "Insights"]
    assert any("Upload your resume" in i.value for i in at.info)


def test_shows_pack_and_saves_to_tracker(app_env):
    from jobpilot.agent.orchestrator import run
    from jobpilot.schemas import ResumeProfile

    pack = run(JD_TEXT, ResumeProfile(**RESUME_JSON), _full_client_without_resume())

    at = AppTest.from_file(APP, default_timeout=TIMEOUT)
    at.session_state["pack"] = pack
    at.run()
    assert not at.exception
    assert any(m.value == "50/100" for m in at.metric)

    next(b for b in at.button if b.label == "Save to tracker").click().run()
    assert not at.exception
    apps = Tracker(app_env).list()
    assert [(a.company, a.score, a.missing_skills) for a in apps] == [("Acme Sdn Bhd", 50, ["Docker", "AWS"])]


def test_tracker_and_insights_tabs(app_env):
    t = Tracker(app_env)
    t.add(Application(company="Acme", role="AI Engineer", score=70, missing_skills=["Docker"]))
    t.close()

    at = AppTest.from_file(APP, default_timeout=TIMEOUT).run()
    assert not at.exception
    assert any(m.label == "Total tracked" and m.value == "1" for m in at.metric)


def _full_client_without_resume():
    """Same as the orchestrator's full run, minus the resume-parse call (we pass a ResumeProfile)."""
    c = _full_client()
    c.responses.pop(1)
    return c


def test_failed_steps_are_shown_not_crashed(app_env):
    from jobpilot.agent.orchestrator import ApplicationPack, run
    from jobpilot.schemas import ResumeProfile

    pack = run(JD_TEXT, ResumeProfile(**RESUME_JSON), _full_client_without_resume())
    broken = ApplicationPack(job=pack.job, resume=pack.resume, match=pack.match, steps=[],
                             failed={"screening": "quota", "skill gaps": "quota", "cover letter": "quota",
                                     "resume bullets": "quota"})
    at = AppTest.from_file(APP, default_timeout=TIMEOUT)
    at.session_state["pack"] = broken
    at.run()
    assert not at.exception
    assert any("Some steps failed" in e.value for e in at.error)


def test_memory_tracker_is_private_to_each_session(app_env, monkeypatch):
    monkeypatch.setenv("JOBPILOT_DB", ":memory:")
    get_settings.cache_clear()
    first = AppTest.from_file(APP, default_timeout=TIMEOUT).run()
    first.session_state["tracker"].add(Application(company="Secret", role="X", score=1))
    second = AppTest.from_file(APP, default_timeout=TIMEOUT).run()
    assert not first.exception and not second.exception
    assert second.session_state["tracker"].list() == []


def test_deleting_one_row_does_not_delete_the_next(app_env, monkeypatch):
    t = Tracker(app_env)
    for name in ("A", "B", "C"):
        t.add(Application(company=name, role="X", score=1))

    # Like the real widget, edits belong to a key: the first key has "delete" ticked on row 1.
    first_key = []

    def fake_editor(df, key, **_):
        first_key[:] = first_key or [key]
        out = df.copy()
        if key == first_key[0]:
            out.loc[0, "delete"] = True
        return out

    monkeypatch.setattr(st, "data_editor", fake_editor)
    at = AppTest.from_file(APP, default_timeout=TIMEOUT).run()
    for _ in range(2):  # the second save must do nothing
        next(b for b in at.button if b.label == "Save changes").click().run()
    assert not at.exception
    assert [a.company for a in t.list()] == ["B", "A"]
