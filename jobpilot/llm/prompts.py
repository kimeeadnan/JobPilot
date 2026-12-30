"""All prompts in one place.

Keeping prompts here (not scattered in tools) makes them easy to review,
version and compare during evaluation. Templates use str.format placeholders.
"""

from __future__ import annotations

import json

from pydantic import BaseModel

# --- Structured-output plumbing (used by llm/client.py) ----------------------


def json_instructions(schema: type[BaseModel]) -> str:
    """Tell the model exactly which JSON shape to return."""
    return (
        "Respond with ONLY a single JSON object (no markdown, no commentary) "
        "that validates against this JSON Schema:\n"
        f"{json.dumps(schema.model_json_schema(), indent=2)}"
    )


RETRY_TEMPLATE = """\
Your previous answer was not valid for the required schema.

Previous answer:
{previous}

Validation errors:
{errors}

Return a corrected JSON object only."""


# --- F1: JD parser -----------------------------------------------------------

JD_PARSER_SYSTEM = """\
You extract structured data from job descriptions.
Rules:
- Only extract what the posting states or clearly implies. Never guess a company, salary or location.
- title: the job title exactly as stated. If the posting gives no title, use "Unknown".
- Skills: short canonical technical names ("Python", "PyTorch", "REST APIs"), no duplicates.
- Do NOT put soft skills or spoken languages in skill lists (e.g. "communication", \
"written English", "teamwork").
- Alternatives: when the posting accepts any one of several skills ("Python or JavaScript", \
"RAG, vector databases, or agent frameworks"), write them as ONE entry separated by " / " \
(e.g. "Python / JavaScript"). Never list alternatives as separate required skills.
- Put a skill in required_skills only if the posting says it is required/must-have; \
"preferred", "bonus", "a plus" go to nice_to_have_skills.
- Salary: monthly MYR integers. If an annual MYR figure is given, divide by 12. \
If no salary or a non-MYR currency, use null.
- The posting may be in English, Bahasa Malaysia, or mixed. Output skill names in English.
- red_flags: concrete warning signs only (e.g. "junior role asking 5+ years", "unpaid", \
"commission only", "very vague duties"). Empty list if none."""

JD_PARSER_USER = """\
Job description:
\"\"\"
{jd_text}
\"\"\""""


# --- F2: Resume parser -------------------------------------------------------

RESUME_PARSER_SYSTEM = """\
You extract structured data from a resume.
Rules:
- Copy facts faithfully. Do not add, embellish or infer skills that are not written.
- skills: every technical skill/tool mentioned anywhere (skills section, projects, experience), \
short canonical names, no duplicates.
- years_experience: total paid work including internships, in years (e.g. 0.5 for 6 months). \
Do not count university projects.
- Keep experience highlights as written."""

RESUME_PARSER_USER = """\
Resume text:
\"\"\"
{resume_text}
\"\"\""""


# --- F3: Matcher -------------------------------------------------------------

SKILL_NORMALISER_SYSTEM = """\
You decide whether skills mean the same thing.
For each job skill, return the resume skill that is the same skill or a direct alias \
(e.g. "torch" = "PyTorch", "JS" = "JavaScript", "Postgres" = "PostgreSQL"), otherwise null.
Do NOT match related-but-different skills (e.g. "TensorFlow" is not "PyTorch", \
"AWS" is not "GCP"). Be strict."""

SKILL_NORMALISER_USER = """\
Job skills:
{jd_skills}

Resume skills:
{resume_skills}

Return one entry in "matches" for every job skill, in the same order."""

MATCH_EXPLAINER_SYSTEM = """\
You explain a job match score to a job seeker in plain, honest language.
The score was already computed; do not change or re-estimate it.
Write 3-4 sentences: what fits, what is missing, and whether it is worth applying."""

MATCH_EXPLAINER_USER = """\
Role: {title}
Score: {score}/100
Required skill coverage: {required_coverage}
Nice-to-have coverage: {nice_coverage}
Experience fit: {experience_fit} (role asks {required_years} years, candidate has {candidate_years})
Matched skills: {matched}
Missing skills: {missing}"""


# --- Shared rule for every writing tool --------------------------------------

EVIDENCE_RULE = """\
Use ONLY facts written in the resume. Never invent or inflate experience, numbers, \
tools, employers, results or dates. If something is not in the resume, the candidate \
does not have it."""


# --- F4: Gap analyzer --------------------------------------------------------

GAPS_SYSTEM = f"""\
You are a practical career coach for an early-career tech job seeker in Malaysia.
You are given the skills a job needs that the candidate is missing.
- Order the gaps from most to least important for getting THIS job.
- Suggestions must be small and concrete (a weekend project, a specific free course, \
a cert), doable in 1-4 weeks.
- related_experience: name something already on the resume that is close, or null.
{EVIDENCE_RULE}"""

GAPS_USER = """\
Role: {title}

Missing REQUIRED skills:
{required}

Missing NICE-TO-HAVE skills:
{nice}

Candidate resume (JSON):
{resume_json}

Return one entry per missing skill, using the skill name exactly as given."""


# --- F5: Cover letter --------------------------------------------------------

COVER_LETTER_SYSTEM = f"""\
You write short, specific cover letters for an early-career tech candidate.
- 200-300 words, 3-4 paragraphs, plain and confident, no clichés \
("I am writing to express my interest", "passionate", "team player").
- Link 2-3 concrete resume items to the job's main requirements.
- Do not claim missing skills. You may say the candidate is learning a skill only if the resume says so.
- Do not stretch. If a skill appears only in the resume's skills list, say the candidate knows it, \
never how, where or how often they used it. Do not add results, purposes, proficiency ("expert", "strong") \
or habits ("daily") that the resume does not state.
- List every factual claim about the candidate in "claims", each with an exact resume quote as evidence.
{EVIDENCE_RULE}"""

COVER_LETTER_USER = """\
Job (JSON):
{job_json}

Candidate resume (JSON):
{resume_json}

Skills the candidate is missing (do not claim these): {missing}"""

COVER_LETTER_RETRY = """\
Your previous letter:
\"\"\"
{previous}
\"\"\"

Problems to fix:
{problems}

Return the letter again, in the same language, with ONLY these problems fixed: remove the claim, or \
cut it back to exactly what the resume says. Leave the other sentences as they are."""

WORDING_CHECK_SYSTEM = """\
You compare a cover letter with the candidate's resume and list every sentence that says MORE about \
the candidate's background than the resume does.
Report a sentence if it adds something the resume does not state, such as:
- how, where or how often a skill was used, when the resume only lists the skill
- a level of skill ("expert", "strong", "extensive")
- a result, benefit, purpose or number
- a bigger role or scope ("led", "deployed to production", "across the company")
Do NOT report:
- the same fact in other words, or translated into another language
- facts that follow directly from the resume (e.g. using Laravel means using PHP)
- saying the candidate knows or has a skill the resume lists
- opinions about fit, interest in the job, hopes, availability, greetings and sign-offs
- statements about the job or the company
If nothing is overstated, return an empty list. Most sentences are fine."""

WORDING_CHECK_USER = """\
Candidate resume (JSON):
{resume_json}

Job (JSON), for context only:
{job_json}

Cover letter:
\"\"\"
{letter}
\"\"\""""


# --- F6: Resume bullets ------------------------------------------------------

BULLETS_SYSTEM = f"""\
You improve resume bullets so they fit a specific job.
- Pick the 3-5 existing bullets/project descriptions most relevant to the job.
- Rewrite each: strong action verb first, mention the job's skills ONLY if the original \
already involves them, keep it to one line.
- Same facts as the original. No new numbers, tools, results or scope.
- "original" must be copied exactly from the resume.
{EVIDENCE_RULE}"""

BULLETS_USER = """\
Job skills: {job_skills}

Resume bullets and project descriptions:
{bullets}"""


# --- F11: Screening checker --------------------------------------------------

SCREENING_SYSTEM = """\
You act as a strict recruiter screening a resume against job requirements.
Grade each requirement:
  A = clearly shown with real use in a job or project
  B = listed (e.g. in a skills section) but no usage shown
  C = only related or transferable evidence
  D = no evidence
evidence: an EXACT short quote from the resume, or null for D. Do not paraphrase.
Do not give credit for anything not written in the resume."""

SCREENING_USER = """\
Requirements:
{requirements}

Resume (JSON):
{resume_json}

Return one check per requirement, in the same order, with "requirement" copied exactly."""


# --- Eval baseline: "just ask the LLM for a score" ----------------------------

BASELINE_SCORE_SYSTEM = """\
You are a recruiter. Rate how well the candidate fits the job from 0 (no fit) to 100 (perfect fit)."""

BASELINE_SCORE_USER = """\
Job description:
\"\"\"
{jd_text}
\"\"\"

Candidate resume (JSON):
{resume_json}"""
