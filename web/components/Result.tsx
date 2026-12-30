"use client";

import { type ReactNode, useState } from "react";
import { download, post, report } from "@/lib/api";
import { useStore } from "@/lib/store";
import type { Grade, Pack } from "@/lib/types";

const MIN_SCORE = 40; // DEFAULT_MIN_SCORE in orchestrator.py
const GRADE_COLOR: Record<Grade, string> = { A: "text-good", B: "text-good", C: "text-warn", D: "text-bad" };
const TABS = ["Screening", "Skill gaps", "Cover letter", "Resume bullets"] as const;

const percent = (v: number | null) => (v === null ? "none listed" : `${Math.round(v * 100)}%`);
const fileName = (pack: Pack) => (pack.job.company ?? "job").toLowerCase().replace(/[^\p{L}\p{N}]+/gu, "_");

function salary({ salary_min_myr: lo, salary_max_myr: hi }: Pack["job"]) {
  const rm = (n: number) => `RM${n.toLocaleString("en-MY")}`;
  if (lo && hi) return `${rm(lo)}–${rm(hi)}/month`;
  return lo || hi ? `${rm((lo || hi)!)}/month` : null;
}

export default function Result({ pack }: { pack: Pack }) {
  const { update, tracked } = useStore();
  const [tab, setTab] = useState<(typeof TABS)[number]>("Screening");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const { job, match, screening } = pack;

  async function attempt(action: () => Promise<void>) {
    setBusy(true);
    setError("");
    try {
      await action();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const save = () =>
    attempt(async () => {
      await post("applications", {
        company: job.company || "Unknown",
        role: job.title,
        score: match.score,
        missing_skills: match.missing_skills,
      });
      update({ tracked: true });
    });

  return (
    <div className="space-y-4">
      <section className="panel space-y-4">
        <div>
          <h1 className="text-2xl font-bold">{job.title}</h1>
          <p className="text-muted">
            {[job.company, job.location, job.seniority !== "unknown" && job.seniority, salary(job)]
              .filter(Boolean)
              .join(" · ")}
          </p>
        </div>

        <Score score={match.score} />

        <dl className="flex flex-wrap gap-x-8 gap-y-2">
          <Fact label="Screening grade">
            {screening ? <b className={GRADE_COLOR[screening.overall_grade]}>{screening.overall_grade}</b> : "n/a"}
          </Fact>
          <Fact label="Required skills">{percent(match.required_skill_coverage)}</Fact>
          <Fact label="Nice-to-have">{percent(match.nice_skill_coverage)}</Fact>
          <Fact label="Experience">{match.experience_fit} what they ask</Fact>
        </dl>

        <p className="max-w-prose">{match.explanation}</p>

        {job.red_flags.length > 0 && (
          <Notice tone="warn" title="Red flags in this posting" items={job.red_flags} />
        )}
        {Object.keys(pack.failed).length > 0 && (
          <Notice
            tone="bad"
            title="Some steps failed. Analyze again to get them."
            items={Object.entries(pack.failed).map(([step, why]) => `${step}: ${why}`)}
          />
        )}

        <div className="flex flex-wrap gap-2">
          <button className="btn btn-primary" onClick={save} disabled={busy || tracked}>
            {tracked ? "Saved to tracker" : "Save to tracker"}
          </button>
          <button
            className="btn"
            disabled={busy}
            onClick={() => attempt(async () => download(`jobpilot_${fileName(pack)}.md`, await report(pack)))}
          >
            Download report
          </button>
        </div>
        {error && <p role="alert" className="text-bad">{error}</p>}
      </section>

      <section className="panel">
        <div className="mb-4 flex flex-wrap gap-x-5 border-b border-line">
          {TABS.map((t) => (
            <button
              key={t}
              aria-pressed={tab === t}
              onClick={() => setTab(t)}
              className="-mb-px border-b-2 border-transparent py-2 text-muted hover:text-ink aria-pressed:border-accent aria-pressed:text-ink"
            >
              {t}
            </button>
          ))}
        </div>
        {tab === "Screening" && <Screening pack={pack} />}
        {tab === "Skill gaps" && <Gaps pack={pack} />}
        {tab === "Cover letter" && <Letter pack={pack} />}
        {tab === "Resume bullets" && <Bullets pack={pack} />}
      </section>
    </div>
  );
}

function Score({ score }: { score: number }) {
  const low = score < MIN_SCORE;
  return (
    <div>
      <p>
        <span className={`text-5xl font-bold tabular-nums ${low ? "text-warn" : "text-good"}`}>{score}</span>
        <span className="text-muted"> / 100 match</span>
      </p>
      <div className="relative mt-3 h-2 rounded-full bg-line">
        <div className={`h-full rounded-full ${low ? "bg-warn" : "bg-good"}`} style={{ width: `${score}%` }} />
        <div className="absolute -inset-y-1 w-0.5 bg-ink" style={{ left: `${MIN_SCORE}%` }} />
      </div>
      <p className="mt-2 text-sm text-muted" style={{ paddingLeft: `${MIN_SCORE}%` }}>
        {MIN_SCORE}: worth applying from here
      </p>
    </div>
  );
}

function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div>
      <dt className="text-sm text-muted">{label}</dt>
      <dd>{children}</dd>
    </div>
  );
}

function Notice({ tone, title, items }: { tone: "warn" | "bad"; title: string; items: string[] }) {
  return (
    <div className={`rounded-md border p-3 ${tone === "bad" ? "border-bad" : "border-warn"}`}>
      <p className={`font-medium ${tone === "bad" ? "text-bad" : "text-warn"}`}>{title}</p>
      <ul className="ml-5 list-disc">
        {items.map((item, i) => (
          <li key={i}>{item}</li>
        ))}
      </ul>
    </div>
  );
}

const Failed = () => <p className="text-muted">This step failed. The reason is shown above.</p>;

function Screening({ pack }: { pack: Pack }) {
  if (!pack.screening) return <Failed />;
  return (
    <>
      <ul className="divide-y divide-line">
        {pack.screening.checks.map((c, i) => (
          <li key={i} className="flex gap-4 py-3">
            <b className={`w-5 shrink-0 text-xl leading-tight ${GRADE_COLOR[c.grade]}`}>{c.grade}</b>
            <div className="min-w-0">
              <p className="font-medium">{c.requirement}</p>
              {c.evidence && <p>“{c.evidence}”</p>}
              {c.note && <p className="text-sm text-muted">{c.note}</p>}
            </div>
          </li>
        ))}
      </ul>
      <p className="mt-3 text-sm text-muted">
        A: shown in real work. B: listed only. C: something related. D: no evidence.
      </p>
    </>
  );
}

function Gaps({ pack }: { pack: Pack }) {
  if (!pack.gaps) return <Failed />;
  if (!pack.gaps.gaps.length) return <p>You have every skill this posting lists.</p>;
  return (
    <ol className="space-y-5">
      {pack.gaps.gaps.map((g) => (
        <li key={g.skill} className="max-w-prose">
          <h3 className="font-semibold">
            {g.skill}
            <span className="font-normal text-muted"> · {g.importance === "required" ? "required" : "nice to have"}</span>
          </h3>
          <p>{g.why_it_matters}</p>
          {g.suggestion && <p><b className="font-medium">Do this:</b> {g.suggestion}</p>}
          {g.related_experience && <p className="text-muted">Close to it on your resume: {g.related_experience}</p>}
        </li>
      ))}
    </ol>
  );
}

const Skipped = () => (
  <p className="text-muted">
    Skipped because the score is under {MIN_SCORE}. Tick “Write materials even if the score is low” and analyze again.
  </p>
);

function Letter({ pack }: { pack: Pack }) {
  const { update } = useStore();
  const [copied, setCopied] = useState("");
  const letter = pack.cover_letter;
  if (!letter) return pack.failed["cover letter"] ? <Failed /> : <Skipped />;

  const warnings = [
    ...letter.unsupported_claims.map((c) => `Not found in your resume: ${c}`),
    ...(letter.overstatements ?? []).map((o) => `Says more than your resume: “${o.sentence}” (${o.problem})`),
    ...(letter.wording_checked === false
      ? ["The wording check could not run, so compare the letter with your resume yourself."]
      : []),
    ...letter.missing_skills_mentioned.map((s) => `Mentions ${s}, which is not on your resume.`),
  ];

  async function copy(text: string) {
    try {
      await navigator.clipboard.writeText(text);
      setCopied("Copied");
    } catch {
      setCopied("Couldn't copy. Select the text instead.");
    }
    setTimeout(() => setCopied(""), 2500);
  }

  return (
    <div className="space-y-3">
      {warnings.length > 0 && <Notice tone="bad" title="Check these before sending" items={warnings} />}
      <textarea
        aria-label="Cover letter"
        className="field min-h-96 leading-relaxed"
        value={letter.body}
        onChange={(e) => update({ pack: { ...pack, cover_letter: { ...letter, body: e.target.value } } })}
      />
      <div className="flex flex-wrap items-center gap-2">
        <button className="btn" onClick={() => copy(letter.body)}>Copy</button>
        <button className="btn" onClick={() => download(`cover_letter_${fileName(pack)}.txt`, letter.body)}>
          Download .txt
        </button>
        <span role="status" className="text-sm text-muted">{copied}</span>
      </div>
    </div>
  );
}

function Bullets({ pack }: { pack: Pack }) {
  if (!pack.bullets) return pack.failed["resume bullets"] ? <Failed /> : <Skipped />;
  if (!pack.bullets.bullets.length) return <p>No rewrites that stay true to your resume.</p>;
  return (
    <ul className="space-y-5">
      {pack.bullets.bullets.map((b, i) => (
        <li key={i} className="max-w-prose">
          <p className="text-muted"><span className="text-sm">Now:</span> {b.original}</p>
          <p className="font-medium"><span className="text-sm font-normal text-muted">Better:</span> {b.rewritten}</p>
          <p className="text-sm text-muted">{b.why}</p>
        </li>
      ))}
    </ul>
  );
}
