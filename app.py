"""Streamlit UI.

    streamlit run app.py

Sidebar: upload your resume once (parsed and cached for the session).
Tabs: Analyze a job -> Tracker -> Insights.
"""

from __future__ import annotations

import dataclasses
import hashlib
import tempfile
from datetime import date
from pathlib import Path

import pandas as pd
import streamlit as st

from jobpilot.agent.orchestrator import DEFAULT_MIN_SCORE, ApplicationPack, run
from jobpilot.cli import format_pack, letter_warnings
from jobpilot.config import ConfigError, get_settings
from jobpilot.llm.client import LLMClient, LLMError, get_client
from jobpilot.schemas import Application, ResumeProfile
from jobpilot.tools.resume_parser import parse_resume
from jobpilot.tracker.db import STATUSES, Tracker, application_from_pack
from jobpilot.tracker.insights import weekly_insights

st.set_page_config(page_title="JobPilot", page_icon="🧭", layout="wide")


# --- shared resources ---------------------------------------------------------


@st.cache_resource
def _shared_tracker(path: str) -> Tracker:
    return Tracker(path)


def get_tracker() -> Tracker:
    """The database file, shared by all sessions: right for one person running it locally.
    JOBPILOT_DB=:memory: (the Docker default) gives each browser session its own private
    tracker instead, so visitors to a public demo never see each other's applications."""
    path = get_settings().db_path
    if path != ":memory:":
        return _shared_tracker(path)
    if "tracker" not in st.session_state:
        st.session_state.tracker = Tracker(path)
    return st.session_state.tracker


def llm_client() -> LLMClient | None:
    """One client per browser session. Key comes from .env, or the sidebar field."""
    if "client" in st.session_state:
        return st.session_state.client
    try:
        settings = get_settings()
        if st.session_state.get("api_key"):
            settings = dataclasses.replace(settings, gemini_api_key=st.session_state.api_key)
        st.session_state.client = get_client(settings)
    except ConfigError as err:
        st.session_state.config_error = str(err)
        return None
    return st.session_state.client


def friendly_error(err: Exception) -> str:
    if isinstance(err, (ConfigError, LLMError, ValueError, FileNotFoundError)):
        return str(err)
    return f"{type(err).__name__}: {err}"


# --- sidebar: API key + resume ------------------------------------------------


def sidebar() -> ResumeProfile | None:
    with st.sidebar:
        st.title("🧭 JobPilot")
        st.caption("Reads a job description, compares it with your resume, and drafts what you need to apply.")

        try:
            has_env_key = bool(get_settings().gemini_api_key)
        except ConfigError:
            has_env_key = False
        if not has_env_key:
            key = st.text_input("Gemini API key", type="password", help="Only kept for this browser session.")
            if key and key != st.session_state.get("api_key"):
                st.session_state.api_key = key
                st.session_state.pop("client", None)

        st.subheader("Your resume")
        upload = st.file_uploader("PDF, TXT or MD", type=["pdf", "txt", "md"])
        if upload is None:
            st.info("Upload your resume to start.")
            return None

        data = upload.getvalue()
        digest = hashlib.sha256(data).hexdigest()
        if st.session_state.get("resume_hash") != digest:
            client = llm_client()
            if client is None:
                st.error(st.session_state.get("config_error", "No LLM configured."))
                return None
            with st.spinner("Reading your resume..."), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / f"resume{Path(upload.name).suffix.lower()}"
                path.write_bytes(data)
                try:
                    st.session_state.resume = parse_resume(path, client)
                    st.session_state.resume_hash = digest
                except Exception as err:  # noqa: BLE001 - show any failure in the UI
                    st.error(friendly_error(err))
                    return None

        resume: ResumeProfile = st.session_state.resume
        st.success(f"{resume.name}: {len(resume.skills)} skills, {resume.years_experience:g} yrs")
        with st.expander("Parsed skills"):
            st.write(", ".join(resume.skills) or "none")

        client = st.session_state.get("client")
        if client:
            u = client.usage
            st.caption(f"Session: {u.calls} LLM calls, {u.input_tokens + u.output_tokens:,} tokens")
        return resume


# --- tab 1: analyze a job -------------------------------------------------------


def analyze_tab(resume: ResumeProfile | None) -> None:
    jd = st.text_area("Paste the job description", height=250, key="jd_text")
    c1, c2, _ = st.columns([1, 1, 3])
    force = c1.checkbox("Write materials even if score is low", help=f"Below {DEFAULT_MIN_SCORE} they're skipped.")
    go = c2.button("Analyze", type="primary", disabled=resume is None or not jd.strip())
    if resume is None:
        st.caption("Upload your resume in the sidebar first.")

    if go:
        st.session_state.pop("pack", None)  # never show an old result next to a new error
        client = llm_client()
        if client is None:
            st.error(st.session_state.get("config_error", "No LLM configured."))
            return
        with st.spinner("Running the agent (about 7 Gemini calls; free tier may pause for rate limits)..."):
            try:
                st.session_state.pack = run(jd, resume, client, force=force)
                st.session_state.saved_pack = False
                st.session_state.pop("letter_text", None)
            except Exception as err:  # noqa: BLE001
                st.error(friendly_error(err))
                return

    pack: ApplicationPack | None = st.session_state.get("pack")
    if pack:
        show_pack(pack)


FAILED_NOTE = "This step failed, see the error above."


def show_pack(pack: ApplicationPack) -> None:
    job, m = pack.job, pack.match
    st.divider()
    st.header(job.title + (f" · {job.company}" if job.company else ""))
    meta = " · ".join(x for x in [job.location, job.seniority, salary(job)] if x)
    if meta:
        st.caption(meta)

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Match score", f"{m.score}/100")
    c2.metric("Screening grade", pack.screening.overall_grade if pack.screening else "n/a")
    c3.metric("Required skills", pct(m.required_skill_coverage))
    c4.metric("Experience", m.experience_fit)

    if pack.failed:
        st.error(
            "Some steps failed. Analyze again to get them.\n\n"
            + "\n".join(f"- **{name}**: {err}" for name, err in pack.failed.items())
        )
    for flag in job.red_flags:
        st.warning(f"Red flag: {flag}")
    st.write(m.explanation)

    t_screen, t_gaps, t_letter, t_bullets, t_steps = st.tabs(
        ["Screening", "Skill gaps", "Cover letter", "Resume bullets", "Agent steps"]
    )

    with t_screen:
        if pack.screening:
            st.dataframe(
                pd.DataFrame([c.model_dump() for c in pack.screening.checks]),
                hide_index=True,
                width="stretch",
            )
        else:
            st.info(FAILED_NOTE)
        st.caption("A = shown with real use · B = listed only · C = related only · D = no evidence")

    with t_gaps:
        if pack.gaps is None:
            st.info(FAILED_NOTE)
        elif not pack.gaps.gaps:
            st.success("No missing skills.")
        for i, g in enumerate(pack.gaps.gaps if pack.gaps else [], 1):
            tag = "required" if g.importance == "required" else "nice to have"
            st.markdown(f"**{i}. {g.skill}** ({tag}): {g.why_it_matters}")
            st.markdown(f"- **Do:** {g.suggestion}")
            if g.related_experience:
                st.markdown(f"- **Already on your resume:** {g.related_experience}")

    with t_letter:
        if "cover letter" in pack.failed:
            st.info(FAILED_NOTE)
        elif pack.cover_letter is None:
            st.info("Skipped because the score is low. Tick the box above and analyze again to write one anyway.")
        else:
            warnings = letter_warnings(pack.cover_letter)
            if warnings:
                st.error("Check these before sending:\n\n" + "\n".join(f"- {w}" for w in warnings))
            letter = st.text_area("Edit before sending", pack.cover_letter.body, height=350, key="letter_text")
            st.download_button("Download .txt", letter, file_name=f"cover_letter_{slug(job.company)}.txt")

    with t_bullets:
        if "resume bullets" in pack.failed:
            st.info(FAILED_NOTE)
        elif pack.bullets is None:
            st.info("Skipped because the score is low.")
        elif not pack.bullets.bullets:
            st.info("No safe rewrites suggested.")
        for b in (pack.bullets.bullets if pack.bullets else []):
            st.markdown(f"~~{b.original}~~  \n**{b.rewritten}**  \n_{b.why}_")

    with t_steps:
        for s in pack.steps:
            st.markdown(f"- {s}")

    st.divider()
    c1, c2 = st.columns([1, 1])
    report = pack
    if pack.cover_letter:  # include the user's edits, not the original draft
        report = pack.model_copy(update={"cover_letter": pack.cover_letter.model_copy(update={"body": letter})})
    c1.download_button("Download full report (.md)", format_pack(report), file_name=f"jobpilot_{slug(job.company)}.md")
    if st.session_state.get("saved_pack"):
        c2.success("Saved to tracker.")
    elif c2.button("Save to tracker"):
        get_tracker().add(application_from_pack(pack))
        st.session_state.saved_pack = True
        st.rerun()


def salary(job) -> str | None:
    lo, hi = job.salary_min_myr, job.salary_max_myr
    if lo and hi:
        return f"RM{lo:,}-{hi:,}/mo"
    if lo or hi:
        return f"RM{(lo or hi):,}/mo"
    return None


def pct(v: float | None) -> str:
    return "n/a" if v is None else f"{v:.0%}"


def slug(text: str | None) -> str:
    return "".join(c if c.isalnum() else "_" for c in (text or "job").lower()).strip("_")


# --- tab 2: tracker --------------------------------------------------------------


def tracker_tab() -> None:
    tracker = get_tracker()
    apps = tracker.list()

    with st.expander("Add an application by hand"):
        with st.form("add_app", clear_on_submit=True):
            c1, c2, c3, c4 = st.columns([2, 2, 1, 1])
            company = c1.text_input("Company")
            role = c2.text_input("Role")
            score = c3.number_input("Score", 0, 100, 0)
            status = c4.selectbox("Status", STATUSES)
            notes = st.text_input("Notes")
            if st.form_submit_button("Add") and company and role:
                tracker.add(Application(company=company, role=role, score=score, status=status, notes=notes))
                st.rerun()

    if not apps:
        st.info("Nothing tracked yet. Analyze a job and click 'Save to tracker'.")
        return

    df = pd.DataFrame(
        [
            {
                "id": a.id,
                "company": a.company,
                "role": a.role,
                "score": a.score,
                "status": a.status,
                "saved": a.date_saved,
                "applied": a.date_applied,
                "notes": a.notes,
                "delete": False,
            }
            for a in apps
        ]
    )
    edited = st.data_editor(
        df,
        hide_index=True,
        width="stretch",
        disabled=["id", "company", "role", "score", "saved", "applied"],
        column_config={
            "status": st.column_config.SelectboxColumn("status", options=list(STATUSES), required=True),
            "score": st.column_config.ProgressColumn("score", min_value=0, max_value=100, format="%d"),
            "delete": st.column_config.CheckboxColumn("delete"),
        },
        # New key after each save: otherwise the old edits (e.g. "delete row 1") would be
        # replayed onto whatever row is now in that position.
        key=f"tracker_editor_{st.session_state.get('editor_version', 0)}",
    )

    if st.button("Save changes", type="primary"):
        changed = 0
        for before, after in zip(df.to_dict("records"), edited.to_dict("records"), strict=True):
            try:
                if after["delete"]:
                    tracker.delete(after["id"])
                    changed += 1
                    continue
                if after["status"] != before["status"]:
                    tracker.set_status(after["id"], after["status"])
                    changed += 1
                if (after["notes"] or "") != (before["notes"] or ""):
                    tracker.set_notes(after["id"], after["notes"] or "")
                    changed += 1
            except KeyError:
                pass  # already deleted from another tab or the CLI
        st.session_state.editor_version = st.session_state.get("editor_version", 0) + 1
        st.toast(f"{changed} change(s) saved")
        st.rerun()


# --- tab 3: insights -------------------------------------------------------------


def insights_tab() -> None:
    ins = weekly_insights(get_tracker().list(), today=date.today())
    st.subheader(f"Week of {ins.week_start:%d %b %Y}")

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Applied this week", ins.applied_this_week)
    c2.metric("Saved this week", ins.saved_this_week)
    c3.metric("Interview rate", pct(ins.interview_rate))
    c4.metric("Offers", ins.offers)

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Total tracked", ins.total_tracked)
    c2.metric("Total applied", ins.total_applied)
    c3.metric("Avg score (applied)", "n/a" if ins.avg_score_applied is None else f"{ins.avg_score_applied:g}")
    c4.metric("Avg score (interviewed)", "n/a" if ins.avg_score_interviewed is None else f"{ins.avg_score_interviewed:g}")

    for tip in ins.tips:
        st.info(tip)
    if ins.follow_ups:
        st.markdown("**Follow up:**\n" + "\n".join(f"- {f}" for f in ins.follow_ups))

    if ins.top_missing_skills:
        st.markdown("**Skills you're missing most often**")
        st.bar_chart(
            pd.DataFrame([s.model_dump() for s in ins.top_missing_skills]).set_index("skill"),
            horizontal=True,
        )


# --- page -------------------------------------------------------------------------

resume = sidebar()
analyze, tracker, insights = st.tabs(["Analyze a job", "Tracker", "Insights"])
with analyze:
    analyze_tab(resume)
with tracker:
    tracker_tab()
with insights:
    insights_tab()
