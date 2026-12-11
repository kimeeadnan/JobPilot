"""Command-line interface.

    python -m jobpilot match JD_FILE RESUME_FILE [--json]
    python -m jobpilot parse-jd JD_FILE
    python -m jobpilot parse-resume RESUME_FILE

JD_FILE can be "-" to read the job description from stdin (paste, then Ctrl+D).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from jobpilot.config import ConfigError
from jobpilot.llm.client import LLMClient, StructuredOutputError, get_client
from jobpilot.schemas import MatchResult
from jobpilot.tools.jd_parser import parse_jd
from jobpilot.tools.matcher import match
from jobpilot.tools.resume_parser import parse_resume


def _read_jd(source: str) -> str:
    if source == "-":
        return sys.stdin.read()
    path = Path(source)
    if not path.exists():
        raise FileNotFoundError(f"Job description not found: {path}")
    return path.read_text(encoding="utf-8")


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


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="jobpilot", description="Score a job description against your resume.")
    sub = parser.add_subparsers(dest="command", required=True)

    m = sub.add_parser("match", help="Parse a JD and resume, then score the fit.")
    m.add_argument("jd", help="Job description text file, or - for stdin.")
    m.add_argument("resume", help="Resume file (.pdf, .txt or .md).")
    m.add_argument("--json", action="store_true", help="Print raw JSON instead of a report.")

    j = sub.add_parser("parse-jd", help="Job description -> JSON.")
    j.add_argument("jd", help="Job description text file, or - for stdin.")

    r = sub.add_parser("parse-resume", help="Resume -> JSON.")
    r.add_argument("resume", help="Resume file (.pdf, .txt or .md).")
    return parser


def main(argv: list[str] | None = None, client: LLMClient | None = None) -> int:
    """Run the CLI. `client` lets tests inject a fake LLM."""
    args = build_parser().parse_args(argv)

    try:
        client = client or get_client()
        if args.command == "parse-jd":
            print(parse_jd(_read_jd(args.jd), client).model_dump_json(indent=2))
        elif args.command == "parse-resume":
            print(parse_resume(args.resume, client).model_dump_json(indent=2))
        else:  # match
            job = parse_jd(_read_jd(args.jd), client)
            resume = parse_resume(args.resume, client)
            result = match(job, resume, client)
            print(result.model_dump_json(indent=2) if args.json else format_match(result, job.title))
    except (ConfigError, FileNotFoundError, ValueError, StructuredOutputError) as err:
        print(f"Error: {err}", file=sys.stderr)
        return 1

    u = client.usage
    print(f"\n[{u.calls} LLM calls, {u.input_tokens}+{u.output_tokens} tokens, {u.seconds:.1f}s]", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
