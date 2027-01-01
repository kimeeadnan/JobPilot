"use client";

import Link from "next/link";
import { type FormEvent, useCallback, useEffect, useState } from "react";
import { get, patch, post, remove } from "@/lib/api";
import { useStore } from "@/lib/store";
import { type Application, STATUSES } from "@/lib/types";

export default function TrackerPage() {
  const { config } = useStore();
  const [apps, setApps] = useState<Application[] | null>(null);
  const [error, setError] = useState("");
  const [confirming, setConfirming] = useState<number | null>(null);

  const load = useCallback(() => get<Application[]>("applications").then(setApps), []);
  useEffect(() => {
    load().catch((err: Error) => setError(err.message));
  }, [load]);

  /** Do a change, then reload either way, so the table always shows what is really stored. */
  async function change(action: () => Promise<unknown>): Promise<boolean> {
    setError("");
    try {
      await action();
      await load();
      return true;
    } catch (err) {
      setError((err as Error).message);
      await load().catch(() => {});
      return false;
    }
  }

  async function add(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    const data = Object.fromEntries(new FormData(form));
    if (await change(() => post("applications", { ...data, score: Number(data.score) || 0 }))) form.reset();
  }

  return (
    <div className="space-y-4">
      <h1 className="text-2xl font-bold">Applications</h1>
      {config?.temporary_tracker && (
        <p className="text-muted">
          You’re a guest, so this list is only in this browser and won’t be kept for long.
          {config.accounts && (
            <>
              {" "}
              <Link href="/login?new" className="text-accent underline">Create an account</Link> to keep it.
            </>
          )}
        </p>
      )}
      {error && <p role="alert" className="panel border-bad text-bad">{error}</p>}

      <details className="panel">
        <summary className="font-medium">Add one by hand</summary>
        <form onSubmit={add} className="mt-3 grid gap-3 sm:grid-cols-[1fr_1fr_6rem_auto] sm:items-end">
          <label className="text-sm">Company<input name="company" required maxLength={200} className="field mt-1" /></label>
          <label className="text-sm">Role<input name="role" required maxLength={200} className="field mt-1" /></label>
          <label className="text-sm">Score<input name="score" type="number" min={0} max={100} className="field mt-1" /></label>
          <button className="btn btn-primary">Add</button>
        </form>
      </details>

      {apps?.length === 0 && <p className="panel text-muted">Nothing here yet. Analyze a job, then save it to the tracker.</p>}
      {!!apps?.length && (
        <div className="overflow-x-auto rounded-lg border border-line bg-surface">
          <table className="w-full min-w-3xl text-left">
            <thead className="border-b border-line text-sm text-muted">
              <tr>
                {["Job", "Score", "Status", "Applied", "Notes", ""].map((h) => (
                  <th key={h} className="px-4 py-2 font-medium">{h}</th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {apps.map((a) => (
                <tr key={a.id}>
                  <td className="px-4 py-3"><b className="font-medium">{a.role}</b><br /><span className="text-muted">{a.company}</span></td>
                  <td className="px-4 py-3 tabular-nums">{a.score}</td>
                  <td className="px-4 py-3">
                    <select
                      aria-label={`Status of ${a.role} at ${a.company}`}
                      className="field w-auto"
                      value={a.status}
                      onChange={(e) => change(() => patch(`applications/${a.id}`, { status: e.target.value }))}
                    >
                      {STATUSES.map((s) => <option key={s}>{s}</option>)}
                    </select>
                  </td>
                  <td className="px-4 py-3 whitespace-nowrap tabular-nums">{a.date_applied ?? "–"}</td>
                  <td className="px-4 py-3">
                    <input
                      key={a.notes}
                      aria-label={`Notes for ${a.role} at ${a.company}`}
                      className="field min-w-48"
                      defaultValue={a.notes}
                      maxLength={5000}
                      onKeyDown={(e) => e.key === "Enter" && e.currentTarget.blur()}
                      onBlur={(e) => {
                        const notes = e.target.value;
                        if (notes !== a.notes) void change(() => patch(`applications/${a.id}`, { notes }));
                      }}
                    />
                  </td>
                  <td className="px-4 py-3 text-right whitespace-nowrap">
                    {confirming === a.id ? (
                      <>
                        <button className="px-2 py-1 font-medium text-bad" onClick={() => { setConfirming(null); void change(() => remove(`applications/${a.id}`)); }}>
                          Delete it
                        </button>
                        <button className="px-2 py-1" onClick={() => setConfirming(null)}>Keep</button>
                      </>
                    ) : (
                      <button className="px-2 py-1 text-muted hover:text-bad" aria-label={`Delete ${a.role} at ${a.company}`} onClick={() => setConfirming(a.id)}>
                        Delete
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
