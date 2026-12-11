"""Tests for tracker (SQLite) and weekly insights."""

from datetime import date, timedelta

import pytest

from jobpilot.cli import main
from jobpilot.schemas import Application
from jobpilot.tracker.db import Tracker
from jobpilot.tracker.insights import weekly_insights

TODAY = date(2026, 12, 10)  # a Thursday; week starts Mon 7 Dec


@pytest.fixture
def tracker(tmp_path):
    t = Tracker(tmp_path / "t.db")
    yield t
    t.close()


def _app(**kw):
    base = {"company": "Acme", "role": "AI Engineer", "score": 60}
    return Application(**{**base, **kw})


# --- db ----------------------------------------------------------------------


def test_add_get_list(tracker):
    a = tracker.add(_app(missing_skills=["Docker", "AWS"], notes="via referral"))
    b = tracker.add(_app(company="Beta", status="applied"))

    assert a.id and b.id and a.id != b.id
    got = tracker.get(a.id)
    assert got.missing_skills == ["Docker", "AWS"]
    assert got.notes == "via referral"
    assert b.date_applied == b.date_saved  # added as 'applied' -> stamped
    assert {x.company for x in tracker.list()} == {"Acme", "Beta"}
    assert [x.company for x in tracker.list("applied")] == ["Beta"]


def test_persists_across_connections(tmp_path):
    path = tmp_path / "t.db"
    Tracker(path).add(_app())
    assert len(Tracker(path).list()) == 1


def test_set_status_stamps_date_applied_once(tracker):
    a = tracker.add(_app())
    assert a.date_applied is None

    applied = tracker.set_status(a.id, "applied", on=date(2026, 12, 1))
    assert applied.date_applied == date(2026, 12, 1)

    interview = tracker.set_status(a.id, "interview", on=date(2026, 12, 8))
    assert interview.date_applied == date(2026, 12, 1)  # unchanged
    assert interview.updated_at == date(2026, 12, 8)


def test_bad_status_and_missing_id(tracker):
    a = tracker.add(_app())
    with pytest.raises(ValueError):
        tracker.set_status(a.id, "ghosted")
    with pytest.raises(KeyError):
        tracker.get(999)
    with pytest.raises(KeyError):
        tracker.delete(999)


def test_notes_and_delete(tracker):
    a = tracker.add(_app())
    assert tracker.set_notes(a.id, "call back Monday").notes == "call back Monday"
    tracker.delete(a.id)
    assert tracker.list() == []


# --- insights ----------------------------------------------------------------


def test_insights_empty():
    ins = weekly_insights([], today=TODAY)
    assert ins.total_tracked == 0
    assert ins.interview_rate is None
    assert "Nothing tracked" in ins.tips[0]


def test_insights_numbers_and_tips():
    old = TODAY - timedelta(days=20)
    apps = [
        _app(company="A", score=80, status="interview", date_saved=old, date_applied=old, missing_skills=["Docker"]),
        _app(company="B", score=70, status="applied", date_saved=old, date_applied=old, missing_skills=["Docker"]),
        _app(company="C", score=50, status="rejected", date_saved=TODAY, date_applied=TODAY,
             missing_skills=["Docker", "AWS"]),
        _app(company="D", score=65, status="saved", date_saved=TODAY, missing_skills=["AWS", "AWS"]),
    ]
    ins = weekly_insights(apps, today=TODAY)

    assert ins.week_start == date(2026, 12, 7)
    assert (ins.saved_this_week, ins.applied_this_week) == (2, 1)
    assert (ins.total_applied, ins.interviews, ins.rejections) == (3, 1, 1)
    assert ins.interview_rate == 0.33
    assert ins.avg_score_applied == 66.7
    assert ins.avg_score_interviewed == 80
    assert [(s.skill, s.jobs) for s in ins.top_missing_skills] == [("Docker", 3), ("AWS", 2)]  # AWS counted once per job
    assert ins.follow_ups == ["B - AI Engineer (20 days, no reply)"]
    assert any("Docker is missing in 3 of 4" in t for t in ins.tips)
    assert any("follow-up" in t for t in ins.tips)


def test_insights_nudges_when_nothing_sent():
    ins = weekly_insights([_app(company="X", score=40), _app(company="Y", score=75)], today=TODAY)
    assert "Start with Y - AI Engineer (score 75)" in ins.tips[0]


def test_insights_flags_low_score_applications():
    apps = [_app(score=30, status="rejected", date_applied=TODAY) for _ in range(3)]
    assert any("scored under 40" in t for t in weekly_insights(apps, today=TODAY).tips)


# --- CLI ---------------------------------------------------------------------


def test_cli_track_flow(tmp_path, capsys, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)  # tracker commands must not need a key
    db = ["--db", str(tmp_path / "t.db")]

    assert main([*db, "track", "add", "Acme", "AI Engineer", "--score", "72"]) == 0
    assert main([*db, "track", "status", "1", "applied"]) == 0
    assert main([*db, "track", "notes", "1", "HR replied"]) == 0
    assert main([*db, "track", "list"]) == 0
    out = capsys.readouterr().out
    assert "Added #1" in out and "applied" in out and "Acme - AI Engineer" in out

    assert main([*db, "insights"]) == 0
    assert "1 applied" in capsys.readouterr().out

    assert main([*db, "track", "delete", "1"]) == 0
    assert main([*db, "track", "delete", "1"]) == 1
    assert "No application with id 1" in capsys.readouterr().err
