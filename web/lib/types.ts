// Mirrors jobpilot/schemas.py. Change both together.

export type Grade = "A" | "B" | "C" | "D";
export const STATUSES = ["saved", "applied", "interview", "rejected", "offer"] as const;
export type Status = (typeof STATUSES)[number];

export interface Resume {
  name: string;
  skills: string[];
  years_experience: number;
  projects: unknown[];
  experience: unknown[];
  education: unknown[];
}

export interface Pack {
  job: {
    title: string;
    company: string | null;
    location: string | null;
    seniority: string;
    salary_min_myr: number | null;
    salary_max_myr: number | null;
    red_flags: string[];
  };
  resume: Resume;
  match: {
    score: number;
    required_skill_coverage: number | null;
    nice_skill_coverage: number | null;
    experience_fit: "below" | "meets" | "above";
    matched_skills: string[];
    missing_skills: string[];
    explanation: string;
  };
  screening: {
    overall_grade: Grade;
    checks: { requirement: string; grade: Grade; evidence: string | null; note: string }[];
  } | null;
  gaps: {
    gaps: {
      skill: string;
      importance: "required" | "nice_to_have";
      why_it_matters: string;
      suggestion: string;
      related_experience: string | null;
    }[];
  } | null;
  cover_letter: {
    body: string;
    unsupported_claims: string[];
    missing_skills_mentioned: string[];
    // Optional: results saved in the browser before this check existed don't have them.
    overstatements?: { sentence: string; problem: string }[];
    wording_checked?: boolean;
  } | null;
  bullets: { bullets: { original: string; rewritten: string; why: string }[]; dropped: number } | null;
  steps: string[];
  failed: Record<string, string>;
}

export interface Application {
  id: number;
  company: string;
  role: string;
  score: number;
  status: Status;
  date_saved: string;
  date_applied: string | null;
  notes: string;
}

export interface Insights {
  week_start: string;
  saved_this_week: number;
  applied_this_week: number;
  total_tracked: number;
  total_applied: number;
  interviews: number;
  offers: number;
  rejections: number;
  interview_rate: number | null;
  avg_score_applied: number | null;
  avg_score_interviewed: number | null;
  top_missing_skills: { skill: string; jobs: number }[];
  follow_ups: string[];
  tips: string[];
}

export interface AppConfig {
  has_key: boolean;
  accounts: boolean;
  user: { id: number; email: string } | null;
  temporary_tracker: boolean;
}
