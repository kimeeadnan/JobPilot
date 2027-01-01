"""Command-line interface.

    python -m jobpilot run JD_FILE RESUME_FILE [--force] [--min-score N] [--out FILE] [--json]
    python -m jobpilot match JD_FILE RESUME_FILE [--json]
    python -m jobpilot parse-jd JD_FILE
    python -m jobpilot parse-resume RESUME_FILE
    python -m jobpilot track add|list|status|notes|delete ...
    python -m jobpilot insights
    python -m jobpilot reset-password EMAIL      (online accounts; needs DATABASE_URL)

JD_FILE can be "-" to read the job description from stdin (paste, then Ctrl+D).
"""

from __future__ import annotations

import argparse
import getpass
import logging
import sys
from pathlib import Path

from sqlalchemy.exc import SQLAlchemyError

from jobpilot.accounts import Accounts
from jobpilot.agent.orchestrator import DEFAULT_MIN_SCORE, ApplicationPack, run
from jobpilot.config import ConfigError, get_settings
from jobpilot.db import url_engine
from jobpilot.llm.client import LLMClient, LLMError, get_client
from jobpilot.schemas import Application, CoverLetter, MatchResult
from jobpilot.tools.jd_parser import parse_jd
from jobpilot.tools.matcher import match
from jobpilot.tools.resume_parser import parse_resume, read_text_file
from jobpilot.tracker.db import STATUSES, Tracker, application_from_pack
from jobpilot.tracker.insights import format_insights, weekly_insights


def _read_jd(source: str) -> str:
    if source == "-":
        return sys.stdin.read()
    path = Path(source)
    if not path.exists():
        raise FileNotFoundError(f"Job description not found: {path}")
    return read_text_file(path)


def _pct(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.0%}"


def format_match(result: MatchResult, title: str) -> str:
    """Human-readable match report."""
    lines = [
        f"{title}",
        f"Score: {result.score}/100",
        f"Required skills: {_pct(result.required_skill_coverage)}   "
        f"Nice-to-have: {_pct(result.nice_skill_coverage)}   "
        f"Experience: {result.experience_fit}",
        f"Matched: {', '.join(result.matched_skills) or 'none'}",
        f"Missing: {', '.join(result.missing_skills) or 'none'}",
        "",
        result.explanation,
    ]
    return "\n".join(lines)


def letter_warnings(letter: CoverLetter) -> list[str]:
    out = [f"Not found in your resume: {c}" for c in letter.unsupported_claims]
    out += [f'Says more than your resume: "{o.sentence}" ({o.problem})' for o in letter.overstatements]
    if not letter.wording_checked:
        out.append("The wording check could not run, so compare the letter with your resume yourself.")
    out += [f"Mentions {s}, which is not on your resume." for s in letter.missing_skills_mentioned]
    return out


def _cell(text: str) -> str:
    """Make text safe inside a Markdown table cell."""
    return " ".join(text.replace("|", "/").split())


def format_pack(pack: ApplicationPack) -> str:
    """Full application pack as Markdown."""
    job, m = pack.job, pack.match
    out = [
        f"# {job.title}" + (f" at {job.company}" if job.company else ""),
        "",
        f"**Match score:** {m.score}/100  |  "
        f"**Screening grade:** {pack.screening.overall_grade if pack.screening else 'n/a'}",
    ]
    if pack.failed:
        out += ["", "> INCOMPLETE: some steps failed. Run it again to get them."]
        out += [f"> - {name}: {err}" for name, err in pack.failed.items()]
    if job.red_flags:
        out += ["", "**Red flags:** " + "; ".join(job.red_flags)]

    out += ["", "## Match", "", format_match(m, job.title).split("\n", 1)[1]]

    if pack.screening:
        out += ["", "## Screening readiness", "", "| Requirement | Grade | Evidence / note |", "|---|---|---|"]
        for c in pack.screening.checks:
            detail = f'"{c.evidence}"' if c.evidence else ""
            detail = " - ".join(x for x in (detail, c.note) if x)
            out.append(f"| {_cell(c.requirement)} | {c.grade} | {_cell(detail)} |")

    if pack.gaps and pack.gaps.gaps:
        out += ["", "## Skill gaps (most important first)", ""]
        for i, g in enumerate(pack.gaps.gaps, 1):
            tag = "required" if g.importance == "required" else "nice to have"
            out.append(f"{i}. **{g.skill}** ({tag}): {g.why_it_matters}")
            out.append(f"   - Do: {g.suggestion}")
            if g.related_experience:
                out.append(f"   - Related on your resume: {g.related_experience}")

    if pack.bullets and pack.bullets.bullets:
        out += ["", "## Resume bullet rewrites", ""]
        for b in pack.bullets.bullets:
            out += [f"- Before: {b.original}", f"  After:  {b.rewritten}", f"  Why:    {b.why}"]

    if pack.cover_letter:
        out += ["", "## Cover letter", "", pack.cover_letter.body]
        warnings = letter_warnings(pack.cover_letter)
        if warnings:
            out += ["", "> WARNING: check these before sending:"] + [f"> - {w}" for w in warnings]

    out += ["", "## Agent steps", ""] + [f"- {s}" for s in pack.steps]
    return "\n".join(out) + "\n"


def format_applications(apps: list[Application]) -> str:
    if not apps:
        return "No applications tracked."
    rows = [f"{'ID':>3}  {'Status':<9}  {'Score':>5}  {'Saved':<10}  {'Applied':<10}  Company - Role"]
    for a in apps:
        applied = a.date_applied.isoformat() if a.date_applied else "-"
        rows.append(f"{a.id:>3}  {a.status:<9}  {a.score:>5}  {a.date_saved.isoformat():<10}  {applied:<10}  "
                    f"{a.company} - {a.role}")
    return "\n".join(rows)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="jobpilot", description="Score a job description against your resume.")
    parser.add_argument("--db", help="Tracker database file (default: JOBPILOT_DB or data/jobpilot.db).")
    sub = parser.add_subparsers(dest="command", required=True)

    a = sub.add_parser("run", help="Full pack: match, screening, gaps, cover letter, bullets.")
    a.add_argument("jd", help="Job description text file, or - for stdin.")
    a.add_argument("resume", help="Resume file (.pdf, .txt or .md).")
    a.add_argument("--force", action="store_true", help="Write cover letter/bullets even for a low score.")
    a.add_argument("--min-score", type=int, default=DEFAULT_MIN_SCORE, help="Skip materials below this score.")
    a.add_argument("--out", help="Also save the Markdown report to this file.")
    a.add_argument("--json", action="store_true", help="Print raw JSON instead of a report.")
    a.add_argument("--save", action="store_true", help="Add the job to the tracker as 'saved'.")

    m = sub.add_parser("match", help="Parse a JD and resume, then score the fit.")
    m.add_argument("jd", help="Job description text file, or - for stdin.")
    m.add_argument("resume", help="Resume file (.pdf, .txt or .md).")
    m.add_argument("--json", action="store_true", help="Print raw JSON instead of a report.")

    j = sub.add_parser("parse-jd", help="Job description -> JSON.")
    j.add_argument("jd", help="Job description text file, or - for stdin.")

    r = sub.add_parser("parse-resume", help="Resume -> JSON.")
    r.add_argument("resume", help="Resume file (.pdf, .txt or .md).")

    t = sub.add_parser("track", help="Application tracker.").add_subparsers(dest="action", required=True)
    ta = t.add_parser("add", help="Add an application by hand.")
    ta.add_argument("company")
    ta.add_argument("role")
    ta.add_argument("--score", type=int, default=0)
    ta.add_argument("--status", choices=STATUSES, default="saved")
    ta.add_argument("--notes", default="")
    tl = t.add_parser("list", help="List applications.")
    tl.add_argument("--status", choices=STATUSES)
    ts = t.add_parser("status", help="Change an application's status.")
    ts.add_argument("id", type=int)
    ts.add_argument("status", choices=STATUSES)
    tn = t.add_parser("notes", help="Replace an application's notes.")
    tn.add_argument("id", type=int)
    tn.add_argument("notes")
    td = t.add_parser("delete", help="Delete an application.")
    td.add_argument("id", type=int)

    sub.add_parser("insights", help="This week's application stats and tips.")
    rp = sub.add_parser("reset-password", help="Set a new password for an online account.")
    rp.add_argument("email")
    return parser


def _track(args, tracker: Tracker) -> None:
    if args.action == "add":
        app = tracker.add(Application(company=args.company, role=args.role, score=args.score,
                                      status=args.status, notes=args.notes))
        print(f"Added #{app.id}: {app.company} - {app.role}")
    elif args.action == "list":
        print(format_applications(tracker.list(args.status)))
    elif args.action == "status":
        app = tracker.set_status(args.id, args.status)
        print(f"#{app.id} {app.company} - {app.role}: {app.status}")
    elif args.action == "notes":
        tracker.set_notes(args.id, args.notes)
        print(f"Updated notes for #{args.id}")
    else:  # delete
        tracker.delete(args.id)
        print(f"Deleted #{args.id}")


def main(argv: list[str] | None = None, client: LLMClient | None = None) -> int:
    """Run the CLI. `client` lets tests inject a fake LLM."""
    args = build_parser().parse_args(argv)
    # Shows "waiting 20s" during rate limits, so a pause doesn't look like a hang.
    logging.basicConfig(level=logging.WARNING, format="%(message)s")
    logging.getLogger("pypdf").setLevel(logging.CRITICAL)  # we print our own message for bad PDFs

    try:
        # Tracker commands need no API key.
        if args.command == "track":
            _track(args, Tracker(args.db))
            return 0
        if args.command == "insights":
            print(format_insights(weekly_insights(Tracker(args.db).list())))
            return 0

        if args.command == "reset-password":
            url = get_settings().database_url
            if not url:
                raise ConfigError("Set DATABASE_URL to the online database first.")
            Accounts(url_engine(url)).set_password(args.email, getpass.getpass("New password: "))
            print("Password changed. That account is logged out everywhere.")
            return 0

        client = client or get_client()
        if args.command == "run":
            pack = run(_read_jd(args.jd), args.resume, client, min_score=args.min_score, force=args.force)
            report = format_pack(pack)
            print(pack.model_dump_json(indent=2) if args.json else report)
            if args.out:
                Path(args.out).parent.mkdir(parents=True, exist_ok=True)
                Path(args.out).write_text(report, encoding="utf-8")
                print(f"Saved report to {args.out}", file=sys.stderr)
            if args.save:
                app = Tracker(args.db).add(application_from_pack(pack))
                print(f"Saved to tracker as #{app.id}", file=sys.stderr)
        elif args.command == "parse-jd":
            print(parse_jd(_read_jd(args.jd), client).model_dump_json(indent=2))
        elif args.command == "parse-resume":
            print(parse_resume(args.resume, client).model_dump_json(indent=2))
        else:  # match
            job = parse_jd(_read_jd(args.jd), client)
            resume = parse_resume(args.resume, client)
            result = match(job, resume, client)
            print(result.model_dump_json(indent=2) if args.json else format_match(result, job.title))
    except (ConfigError, LLMError, OSError, ValueError, KeyError, SQLAlchemyError) as err:
        msg = err.args[0] if isinstance(err, KeyError) and err.args else err
        print(f"Error: {msg}", file=sys.stderr)
        return 1

    u = client.usage
    print(f"\n[{u.calls} LLM calls, {u.input_tokens}+{u.output_tokens} tokens, {u.seconds:.1f}s]", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
