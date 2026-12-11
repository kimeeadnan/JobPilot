"""F9: weekly insights from the tracker.

Pure Python over the tracker rows, no LLM: the numbers are facts, and the tips
are simple rules on those facts. `today` is a parameter so tests can fix the date.
"""

from __future__ import annotations

from collections import Counter
from datetime import date, timedelta

from pydantic import BaseModel

from jobpilot.schemas import Application

FOLLOW_UP_DAYS = 14  # no reply after this long -> nudge to follow up
LOW_SCORE = 40
TOP_SKILLS = 5

RESPONDED = ("interview", "offer")


class SkillCount(BaseModel):
    skill: str
    jobs: int


class WeeklyInsights(BaseModel):
    week_start: date
    saved_this_week: int
    applied_this_week: int
    total_tracked: int
    total_applied: int
    interviews: int
    offers: int
    rejections: int
    interview_rate: float | None  # interviews+offers / applied, None if nothing applied
    avg_score_applied: float | None
    avg_score_interviewed: float | None
    top_missing_skills: list[SkillCount]
    follow_ups: list[str]
    tips: list[str]


def _avg(values: list[int]) -> float | None:
    return round(sum(values) / len(values), 1) if values else None


def weekly_insights(apps: list[Application], today: date | None = None) -> WeeklyInsights:
    today = today or date.today()
    week_start = today - timedelta(days=today.weekday())  # Monday

    applied = [a for a in apps if a.date_applied is not None]
    responded = [a for a in applied if a.status in RESPONDED]
    saved_only = [a for a in apps if a.status == "saved"]

    skill_counts = Counter(s for a in apps for s in dict.fromkeys(a.missing_skills))
    top = [SkillCount(skill=s, jobs=n) for s, n in skill_counts.most_common(TOP_SKILLS)]

    stale = [
        a for a in applied if a.status == "applied" and (today - a.date_applied).days >= FOLLOW_UP_DAYS
    ]
    follow_ups = [f"{a.company} - {a.role} ({(today - a.date_applied).days} days, no reply)" for a in stale]

    insights = WeeklyInsights(
        week_start=week_start,
        saved_this_week=sum(a.date_saved >= week_start for a in apps),
        applied_this_week=sum(a.date_applied >= week_start for a in applied),
        total_tracked=len(apps),
        total_applied=len(applied),
        interviews=sum(a.status == "interview" for a in apps),
        offers=sum(a.status == "offer" for a in apps),
        rejections=sum(a.status == "rejected" for a in apps),
        interview_rate=round(len(responded) / len(applied), 2) if applied else None,
        avg_score_applied=_avg([a.score for a in applied]),
        avg_score_interviewed=_avg([a.score for a in responded]),
        top_missing_skills=top,
        follow_ups=follow_ups,
        tips=[],
    )
    insights.tips = _tips(insights, applied, saved_only)
    return insights


def _tips(ins: WeeklyInsights, applied: list[Application], saved_only: list[Application]) -> list[str]:
    tips: list[str] = []

    if ins.total_tracked == 0:
        return ["Nothing tracked yet. Run a job through JobPilot and save it to start."]

    if ins.applied_this_week == 0 and saved_only:
        best = max(saved_only, key=lambda a: a.score)
        tips.append(
            f"No applications sent this week, but {len(saved_only)} saved. "
            f"Start with {best.company} - {best.role} (score {best.score})."
        )

    if ins.top_missing_skills and ins.top_missing_skills[0].jobs >= 3:
        s = ins.top_missing_skills[0]
        tips.append(
            f"{s.skill} is missing in {s.jobs} of {ins.total_tracked} jobs. "
            "Closing that one gap would lift the most scores."
        )

    low = [a for a in applied if a.score < LOW_SCORE]
    if len(low) >= 3 and not any(a.status in RESPONDED for a in low):
        tips.append(
            f"{len(low)} applications scored under {LOW_SCORE} and none got an interview. "
            "Spend that time on better-matched roles."
        )

    if ins.follow_ups:
        tips.append(f"{len(ins.follow_ups)} application(s) waiting {FOLLOW_UP_DAYS}+ days. Send a short follow-up.")

    if len(applied) >= 5 and ins.interview_rate == 0:
        tips.append("5+ applications and no interviews yet: get your resume reviewed, or check screening grades.")

    return tips


def format_insights(ins: WeeklyInsights) -> str:
    def pct(v: float | None) -> str:
        return "n/a" if v is None else f"{v:.0%}"

    def num(v: float | None) -> str:
        return "n/a" if v is None else f"{v:g}"

    lines = [
        f"Week of {ins.week_start:%d %b %Y}",
        f"This week: {ins.saved_this_week} saved, {ins.applied_this_week} applied",
        f"All time: {ins.total_tracked} tracked, {ins.total_applied} applied, {ins.interviews} interviews, "
        f"{ins.offers} offers, {ins.rejections} rejections",
        f"Interview rate: {pct(ins.interview_rate)}   Avg score applied: {num(ins.avg_score_applied)}   "
        f"Avg score interviewed: {num(ins.avg_score_interviewed)}",
    ]
    if ins.top_missing_skills:
        lines.append("Most-missed skills: " + ", ".join(f"{s.skill} ({s.jobs})" for s in ins.top_missing_skills))
    if ins.follow_ups:
        lines += ["", "Follow up:"] + [f"  - {f}" for f in ins.follow_ups]
    if ins.tips:
        lines += ["", "Tips:"] + [f"  - {t}" for t in ins.tips]
    return "\n".join(lines)
