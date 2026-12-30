"use client";

import { useEffect, useState } from "react";
import { get } from "@/lib/api";
import type { Insights } from "@/lib/types";

export default function InsightsPage() {
  const [data, setData] = useState<Insights | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    get<Insights>("insights").then(setData, (err: Error) => setError(err.message));
  }, []);

  if (error) return <p role="alert" className="panel border-bad text-bad">{error}</p>;
  if (!data) return null;

  const week = new Date(`${data.week_start}T00:00`).toLocaleDateString("en-MY", { day: "numeric", month: "long" });
  const rows: [string, string | number][] = [
    ["Tracked", data.total_tracked],
    ["Applied", data.total_applied],
    ["Interviews", data.interviews],
    ["Offers", data.offers],
    ["Rejections", data.rejections],
    ["Interview rate", data.interview_rate === null ? "–" : `${Math.round(data.interview_rate * 100)}%`],
    ["Average score, applied", data.avg_score_applied ?? "–"],
    ["Average score, interviewed", data.avg_score_interviewed ?? "–"],
  ];
  const most = Math.max(1, ...data.top_missing_skills.map((s) => s.jobs));

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-2xl font-bold">Week of {week}</h1>
        <p className="text-muted">{data.applied_this_week} applied and {data.saved_this_week} saved this week.</p>
      </div>

      {data.tips.length > 0 && (
        <section className="panel">
          <h2 className="font-semibold">What to do next</h2>
          <ul className="mt-2 ml-5 max-w-prose list-disc space-y-1">{data.tips.map((t) => <li key={t}>{t}</li>)}</ul>
        </section>
      )}

      <div className="grid items-start gap-4 md:grid-cols-2">
        <section className="panel">
          <h2 className="font-semibold">All time</h2>
          <dl className="mt-2 divide-y divide-line">
            {rows.map(([label, value]) => (
              <div key={label} className="flex justify-between py-1.5">
                <dt className="text-muted">{label}</dt>
                <dd className="tabular-nums">{value}</dd>
              </div>
            ))}
          </dl>
        </section>

        <div className="space-y-4">
          {data.top_missing_skills.length > 0 && (
            <section className="panel">
              <h2 className="font-semibold">Skills you’re missing most often</h2>
              <ul className="mt-3 space-y-3">
                {data.top_missing_skills.map((s) => (
                  <li key={s.skill}>
                    <div className="flex justify-between gap-4"><span>{s.skill}</span><span className="text-muted">{s.jobs} {s.jobs === 1 ? "job" : "jobs"}</span></div>
                    <div className="mt-1 h-1.5 rounded-full bg-accent" style={{ width: `${(100 * s.jobs) / most}%` }} />
                  </li>
                ))}
              </ul>
            </section>
          )}
          {data.follow_ups.length > 0 && (
            <section className="panel">
              <h2 className="font-semibold">Follow up on these</h2>
              <ul className="mt-2 ml-5 list-disc">{data.follow_ups.map((f) => <li key={f}>{f}</li>)}</ul>
            </section>
          )}
        </div>
      </div>
    </div>
  );
}
