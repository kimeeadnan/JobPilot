"use client";

import { useState } from "react";
import Result from "@/components/Result";
import ResumePanel from "@/components/ResumePanel";
import { useStore } from "@/lib/store";

const MIN_JD = 50; // MIN_JD_CHARS in jd_parser.py
const MAX_JD = 30_000;

export default function AnalyzePage() {
  const { ready, resume, jd, pack, update, running, steps, error, run, stop } = useStore();
  const [force, setForce] = useState(false);
  if (!ready) return null; // saved state lives in the browser

  const length = jd.trim().length;
  const blocker = !resume ? "Upload your resume first." : length < MIN_JD ? "Paste the full job description." : "";

  return (
    <div className="grid items-start gap-6 lg:grid-cols-[22rem_minmax(0,1fr)]">
      <div className="space-y-4">
        <ResumePanel />
        <form
          className="panel space-y-3"
          onSubmit={(e) => {
            e.preventDefault();
            run(force);
          }}
        >
          <label className="block font-semibold">
            Job description
            <textarea
              className="field mt-2 min-h-64 font-normal"
              placeholder="Paste the whole posting"
              maxLength={MAX_JD}
              value={jd}
              onChange={(e) => update({ jd: e.target.value })}
            />
          </label>
          <label className="flex items-start gap-2 text-sm">
            <input type="checkbox" className="mt-1" checked={force} onChange={(e) => setForce(e.target.checked)} />
            Write materials even if the score is low
          </label>
          {running ? (
            <button type="button" className="btn w-full" onClick={stop}>Stop</button>
          ) : (
            <button className="btn btn-primary w-full" disabled={!!blocker}>Analyze</button>
          )}
          {blocker && !running && <p className="text-sm text-muted">{blocker}</p>}
        </form>
      </div>

      <div className="space-y-4">
        {error && <p role="alert" className="panel border-bad text-bad">{error}</p>}
        {running && (
          <section className="panel" aria-live="polite">
            <h2 className="font-semibold">Working on it</h2>
            <p className="text-sm text-muted">Usually about a minute. Free Gemini keys can pause for rate limits.</p>
            <ol className="mt-3 space-y-1">
              {steps.map((s, i) => (
                <li key={i}><span className="text-good">✓</span> {s}</li>
              ))}
              <li className="animate-pulse text-muted motion-reduce:animate-none">Next step…</li>
            </ol>
          </section>
        )}
        {pack && !running && <Result pack={pack} />}
        {!pack && !running && !error && (
          <section className="panel text-muted">
            <h1 className="text-xl font-semibold text-ink">See how well you fit a job</h1>
            <p className="mt-2 max-w-prose">
              Upload your resume and paste a posting. You get a match score, a check of each requirement with proof from
              your resume, the skills to work on, and a cover letter that sticks to what you have really done.
            </p>
          </section>
        )}
      </div>
    </div>
  );
}
