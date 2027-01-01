"use client";

import { useRouter } from "next/navigation";
import { type FormEvent, useEffect, useState } from "react";
import { act } from "@/lib/api";
import { useStore } from "@/lib/store";

export default function LoginPage() {
  const router = useRouter();
  const { config, refreshConfig } = useStore();
  const [isNew, setIsNew] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => setIsNew(new URLSearchParams(location.search).has("new")), []);
  useEffect(() => {
    if (config?.user) router.replace("/tracker");
  }, [config, router]);

  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const { email, password } = Object.fromEntries(new FormData(e.currentTarget));
    setBusy(true);
    setError("");
    try {
      await act(isNew ? "auth/register" : "auth/login", { email, password });
      await refreshConfig(); // then the effect above moves on to the tracker
    } catch (err) {
      setError((err as Error).message);
      setBusy(false);
    }
  }

  if (!config || config.user) return null;
  if (!config.accounts) return <p className="panel">This copy of JobPilot runs without accounts. Everything is already saved.</p>;

  return (
    <section className="panel mx-auto max-w-md">
      <h1 className="text-2xl font-bold">{isNew ? "Create your account" : "Log in"}</h1>
      <p className="mt-1 text-muted">
        {isNew ? "Keep your tracker and open it on any device." : "Open your saved tracker."} What you tracked as a guest
        comes with you.
      </p>
      <form onSubmit={submit} className="mt-4 space-y-3">
        <label className="block">
          Email
          <input name="email" type="email" autoComplete="email" required className="field mt-1" />
        </label>
        <label className="block">
          Password
          <input
            name="password"
            type="password"
            autoComplete={isNew ? "new-password" : "current-password"}
            minLength={isNew ? 10 : undefined}
            aria-describedby={isNew ? "password-hint" : undefined}
            required
            className="field mt-1"
          />
        </label>
        {isNew && (
          <p id="password-hint" className="text-sm text-muted">
            At least 10 characters. Keep it somewhere safe: there is no reset by email yet.
          </p>
        )}
        {error && <p role="alert" className="text-bad">{error}</p>}
        <button className="btn btn-primary w-full" disabled={busy}>{isNew ? "Create account" : "Log in"}</button>
      </form>
      <button className="mt-4 text-accent underline" onClick={() => { setIsNew(!isNew); setError(""); }}>
        {isNew ? "I already have an account" : "I need an account"}
      </button>
    </section>
  );
}
