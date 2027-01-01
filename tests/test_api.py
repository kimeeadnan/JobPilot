"""Tests for the HTTP API, with the fake LLM client."""

import json

import pytest
from fastapi.testclient import TestClient

from jobpilot.api import main as api
from jobpilot.config import get_settings
from jobpilot.llm.client import LLMError
from tests.conftest import JD_TEXT, RESUME_JSON, RESUME_TEXT, FakeClient
from tests.test_orchestrator import _full_client_without_resume


@pytest.fixture
def http(tmp_path, monkeypatch):
    monkeypatch.setenv("JOBPILOT_DB", str(tmp_path / "api.db"))
    monkeypatch.setenv("GEMINI_API_KEY", "")
    monkeypatch.setenv("DATABASE_URL", "")
    get_settings.cache_clear()
    api._guests.clear()
    yield TestClient(api.app)
    api.app.dependency_overrides.clear()
    get_settings.cache_clear()


def use(client):
    api.app.dependency_overrides[api.llm_client] = lambda: client


def events(resp):
    return [json.loads(line) for line in resp.text.splitlines()]


def upload(http, data, name="cv.txt"):
    return http.post("/api/resume", files={"file": (name, data)})


def test_resume_upload(http):
    use(FakeClient([RESUME_JSON]))
    r = upload(http, RESUME_TEXT.encode())
    assert r.status_code == 200 and r.json()["name"] == "Ali bin Abu"


@pytest.mark.parametrize(
    "data, name, status, detail",
    [
        (b"x", "cv.docx", 422, "PDF, TXT or MD"),
        (b"x", "cv.txt", 422, "characters"),
        (b"not a pdf", "cv.pdf", 422, "damaged"),
        (b"x" * (api.MAX_RESUME_BYTES + 1), "cv.txt", 413, "5 MB"),
    ],
)
def test_bad_uploads(http, data, name, status, detail):
    use(FakeClient([]))
    r = upload(http, data, name)
    assert r.status_code == status and detail in r.json()["detail"]


def test_missing_key(http):
    assert http.get("/api/config").json() == {
        "has_key": False, "accounts": False, "user": None, "temporary_tracker": False
    }
    r = upload(http, RESUME_TEXT.encode())
    assert r.status_code == 400 and "API key" in r.json()["detail"]


def test_visitor_key_is_used(http):
    assert api.llm_client("visitor-key")._client._api_client.api_key == "visitor-key"


def test_analyze_streams_steps_then_result_and_report(http):
    use(_full_client_without_resume())
    r = http.post("/api/analyze", json={"jd": JD_TEXT, "resume": RESUME_JSON})
    ev = events(r)

    assert [e["type"] for e in ev[:-1]] == ["step"] * (len(ev) - 1)
    assert "Parsed JD" in ev[0]["message"]
    pack = ev[-1]["pack"]
    assert pack["match"]["score"] == 50

    md = http.post("/api/report", json=pack)
    assert md.text.startswith("# Junior AI Engineer at Acme Sdn Bhd")


def test_analyze_errors_are_events(http):
    use(FakeClient([]))
    assert "too short" in events(http.post("/api/analyze", json={"jd": "hi", "resume": RESUME_JSON}))[-1]["message"]

    class Down(FakeClient):
        def _generate(self, *a, **k):
            raise LLMError("quota used up")

    use(Down())
    ev = events(http.post("/api/analyze", json={"jd": JD_TEXT, "resume": RESUME_JSON}))
    assert ev == [{"type": "error", "message": "quota used up"}]


def test_slow_steps_send_heartbeats(http, monkeypatch):
    import time

    monkeypatch.setattr(api, "HEARTBEAT_SECONDS", 0.02)

    class Slow(FakeClient):
        def _generate(self, *a, **k):
            time.sleep(0.1)
            raise LLMError("done")

    use(Slow())
    types = [e["type"] for e in events(http.post("/api/analyze", json={"jd": JD_TEXT, "resume": RESUME_JSON}))]
    assert "ping" in types and types[-1] == "error"


def test_tracker_crud_and_insights(http):
    a = http.post("/api/applications", json={"company": "Acme", "role": "AI", "score": 70, "missing_skills": ["AWS"]})
    assert a.status_code == 201
    url = f"/api/applications/{a.json()['id']}"

    changed = http.patch(url, json={"status": "applied", "notes": "sent"}).json()
    assert changed["status"] == "applied" and changed["date_applied"] and changed["notes"] == "sent"
    assert http.patch(url, json={"notes": ""}).json()["status"] == "applied"  # untouched
    assert http.patch(url, json={"status": "ghosted"}).status_code == 422
    assert http.get("/api/insights").json()["total_applied"] == 1

    assert http.delete(url).status_code == 204
    assert http.delete(url).status_code == 404
    assert http.get("/api/applications").json() == []


def test_temporary_trackers_are_private(http, monkeypatch):
    monkeypatch.setenv("JOBPILOT_DB", ":memory:")
    get_settings.cache_clear()
    me, you = {"X-Session-Id": "me"}, {"X-Session-Id": "you"}
    http.post("/api/applications", json={"company": "Secret", "role": "X"}, headers=me)

    assert len(http.get("/api/applications", headers=me).json()) == 1
    assert http.get("/api/applications", headers=you).json() == []
    assert http.get("/api/applications").status_code == 400
