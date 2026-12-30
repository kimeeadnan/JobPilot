"use client";

import { useState } from "react";
import { getKey, setKey, uploadResume } from "@/lib/api";
import { useStore } from "@/lib/store";

export default function ResumePanel() {
  const { resume, config, update, running } = useStore();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function upload(file: File | undefined) {
    if (!file) return;
    setBusy(true);
    setError("");
    try {
      update({ resume: await uploadResume(file) });
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="panel space-y-3">
      <h2 className="font-semibold">Your resume</h2>

      {config && !config.has_key && (
        <label className="block text-sm">
          Gemini API key
          <input
            type="password"
            autoComplete="off"
            defaultValue={getKey()}
            onChange={(e) => setKey(e.target.value)}
            className="field mt-1"
          />
          <span className="text-muted">Kept in this tab only.</span>
        </label>
      )}

      {resume && (
        <div>
          <p>
            <strong>{resume.name}</strong>
            <span className="text-muted">
              {" "}
              · {resume.skills.length} skills · {resume.years_experience} yrs
            </span>
          </p>
          <details className="mt-1 text-sm text-muted">
            <summary>Skills found</summary>
            <p className="mt-1">{resume.skills.join(", ") || "None"}</p>
          </details>
        </div>
      )}

      <label className={`btn inline-block text-sm focus-within:outline-2 focus-within:outline-accent ${busy || running ? "opacity-50" : "cursor-pointer"}`}>
        {busy ? "Reading your resume…" : resume ? "Replace resume" : "Upload resume"}
        <input
          type="file"
          accept=".pdf,.txt,.md"
          className="sr-only"
          disabled={busy || running}
          onChange={(e) => {
            void upload(e.target.files?.[0]);
            e.target.value = ""; // so picking the same file again retries
          }}
        />
      </label>
      <p className="text-sm text-muted">PDF, TXT or MD. Its text is sent to Google Gemini to be read.</p>
      {error && <p role="alert" className="text-sm text-bad">{error}</p>}
    </section>
  );
}
