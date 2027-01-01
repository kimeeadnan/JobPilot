"use client";

// Lives in the root layout, so an analysis keeps running while you look at the tracker.
// Resume and last result stay in this browser (localStorage) and survive a reload.

import { createContext, type ReactNode, useCallback, useContext, useEffect, useRef, useState } from "react";
import { analyze, forgetBrowser, get } from "./api";
import type { AppConfig, Pack, Resume } from "./types";

interface Saved {
  resume: Resume | null;
  jd: string;
  pack: Pack | null; // cover_letter.body includes the user's edits
  tracked: boolean;
}

interface Store extends Saved {
  ready: boolean;
  config: AppConfig | null;
  refreshConfig: () => Promise<void>; // after logging in
  clear: () => void; // after logging out
  update: (change: Partial<Saved>) => void;
  running: boolean;
  steps: string[];
  error: string;
  run: (force: boolean) => void;
  stop: () => void;
}

const STORAGE = "jobpilot.v1";
const EMPTY: Saved = { resume: null, jd: "", pack: null, tracked: false };
const Context = createContext<Store | null>(null);

export function useStore(): Store {
  const store = useContext(Context);
  if (!store) throw new Error("useStore must be used inside StoreProvider");
  return store;
}

export function StoreProvider({ children }: { children: ReactNode }) {
  const [saved, setSaved] = useState<Saved>(EMPTY);
  const [ready, setReady] = useState(false);
  const [config, setConfig] = useState<AppConfig | null>(null);
  const [running, setRunning] = useState(false);
  const [steps, setSteps] = useState<string[]>([]);
  const [error, setError] = useState("");
  const abort = useRef<AbortController | null>(null);

  const refreshConfig = useCallback(async () => setConfig(await get<AppConfig>("config")), []);

  useEffect(() => {
    try {
      setSaved({ ...EMPTY, ...JSON.parse(localStorage.getItem(STORAGE) ?? "{}") });
    } catch {
      // unreadable: start fresh
    }
    setReady(true);
    refreshConfig().catch((err: Error) => setError(err.message));
  }, [refreshConfig]);

  useEffect(() => {
    if (!ready) return;
    try {
      localStorage.setItem(STORAGE, JSON.stringify(saved));
    } catch {
      // storage full or blocked: the app still works, it just won't survive a reload
    }
  }, [ready, saved]);

  const update = useCallback((change: Partial<Saved>) => setSaved((s) => ({ ...s, ...change })), []);

  /** Wipe the resume, results and key, so the next person on this computer can't see them. */
  function clear() {
    abort.current?.abort();
    forgetBrowser();
    setSaved(EMPTY);
    setSteps([]);
    setError("");
    setConfig((c) => c && { ...c, user: null, temporary_tracker: true });
  }

  async function run(force: boolean) {
    if (!saved.resume || running) return;
    const controller = new AbortController();
    abort.current = controller;
    setRunning(true);
    setSteps([]);
    setError("");
    update({ pack: null, tracked: false });
    try {
      const input = { jd: saved.jd, resume: saved.resume, force };
      const pack = await analyze(input, (s) => setSteps((all) => [...all, s]), controller.signal);
      update({ pack });
    } catch (err) {
      if (!controller.signal.aborted) setError((err as Error).message);
    } finally {
      setRunning(false);
    }
  }

  return (
    <Context
      value={{
        ...saved,
        ready,
        config,
        refreshConfig,
        clear,
        update,
        running,
        steps,
        error,
        run,
        stop: () => abort.current?.abort(),
      }}
    >
      {children}
    </Context>
  );
}
