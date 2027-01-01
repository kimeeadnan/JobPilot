"use client";

import { useRouter } from "next/navigation";
import { type FormEvent, useEffect, useState } from "react";
import { act } from "@/lib/api";
import { useStore } from "@/lib/store";

export default function AccountPage() {
  const router = useRouter();
  const { config, clear } = useStore();
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    if (config && !config.user) router.replace("/login");
  }, [config, router]);
  if (!config?.user) return null;

  async function attempt(action: () => Promise<void>) {
    setMessage("");
    setError("");
    try {
      await action();
    } catch (err) {
      setError((err as Error).message);
    }
  }

  const logOut = () =>
    attempt(async () => {
      await act("auth/logout");
      clear();
    });

  function changePassword(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    void attempt(async () => {
      await act("auth/password", Object.fromEntries(new FormData(form)));
      form.reset();
      setMessage("Password changed. Your other devices are logged out.");
    });
  }

  function deleteAccount(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const body = Object.fromEntries(new FormData(e.currentTarget));
    void attempt(async () => {
      await act("auth/delete", body);
      clear();
    });
  }

  return (
    <div className="mx-auto max-w-md space-y-4">
      <section className="panel">
        <h1 className="text-2xl font-bold">Your account</h1>
        <p className="mt-1 break-words text-muted">{config.user.email}</p>
        <button className="btn mt-4" onClick={logOut}>Log out</button>
        <p className="mt-2 text-sm text-muted">Logging out also clears your resume and results from this browser.</p>
      </section>

      {error && <p role="alert" className="panel border-bad text-bad">{error}</p>}
      {message && <p role="status" className="panel text-good">{message}</p>}

      <form onSubmit={changePassword} className="panel space-y-3">
        <h2 className="font-semibold">Change password</h2>
        <label className="block">
          Current password
          <input name="password" type="password" autoComplete="current-password" required className="field mt-1" />
        </label>
        <label className="block">
          New password
          <input name="new_password" type="password" autoComplete="new-password" minLength={10} required className="field mt-1" />
        </label>
        <button className="btn">Change password</button>
      </form>

      <details className="panel">
        <summary className="font-semibold">Delete account</summary>
        <form onSubmit={deleteAccount} className="mt-3 space-y-3">
          <p>This deletes your account and every application you saved. It can’t be undone.</p>
          <label className="block">
            Your password
            <input name="password" type="password" autoComplete="current-password" required className="field mt-1" />
          </label>
          <button className="btn border-bad text-bad">Delete my account</button>
        </form>
      </details>
    </div>
  );
}
