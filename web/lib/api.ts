import type { Pack, Resume } from "./types";

const KEY = "jobpilot.key";
const SESSION = "jobpilot.session";

export const getKey = () => sessionStorage.getItem(KEY) ?? "";
export const setKey = (key: string) => sessionStorage.setItem(KEY, key.trim());

/** Forget the key and guest id, so the next person on this browser starts clean. */
export function forgetBrowser() {
  sessionStorage.removeItem(KEY);
  localStorage.removeItem(SESSION);
}

function sessionId(): string {
  let id = localStorage.getItem(SESSION);
  if (!id) {
    // Not crypto.randomUUID(): browsers hide it on plain-http addresses such as a LAN IP.
    id = Array.from(crypto.getRandomValues(new Uint8Array(16)), (b) => b.toString(16).padStart(2, "0")).join("");
    localStorage.setItem(SESSION, id);
  }
  return id;
}

async function send(path: string, init: RequestInit = {}): Promise<Response> {
  const headers = new Headers(init.headers);
  headers.set("X-Session-Id", sessionId());
  if (getKey()) headers.set("X-Gemini-Key", getKey());

  let res: Response;
  try {
    res = await fetch(`/api/${path}`, { ...init, headers });
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") throw err;
    throw new Error("Couldn't reach JobPilot. Check that it's still running.");
  }
  if (!res.ok) throw new Error(await errorMessage(res));
  return res;
}

async function errorMessage(res: Response): Promise<string> {
  const detail = (await res.json().catch(() => null))?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail) && detail[0]?.msg) return `${detail[0].loc?.at(-1) ?? "Input"}: ${detail[0].msg}`;
  return `Request failed (${res.status}).`;
}

const json = (method: string, body: unknown): RequestInit => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export const get = async <T>(path: string): Promise<T> => (await send(path)).json();
export const post = async <T>(path: string, body: unknown): Promise<T> => (await send(path, json("POST", body))).json();
export const patch = async <T>(path: string, body: unknown): Promise<T> =>
  (await send(path, json("PATCH", body))).json();
export const act = (path: string, body: unknown = {}) => send(path, json("POST", body)); // no reply needed
export const remove = (path: string) => send(path, { method: "DELETE" });
export const report = async (pack: Pack) => (await send("report", json("POST", pack))).text();

export async function uploadResume(file: File): Promise<Resume> {
  const body = new FormData();
  body.append("file", file);
  return (await send("resume", { method: "POST", body })).json();
}

type Event =
  | { type: "step"; message: string }
  | { type: "ping" }
  | { type: "result"; pack: Pack }
  | { type: "error"; message: string };

/** Runs the agent, calling onStep as each step finishes. */
export async function analyze(
  input: { jd: string; resume: Resume; force: boolean },
  onStep: (message: string) => void,
  signal: AbortSignal,
): Promise<Pack> {
  const res = await send("analyze", { ...json("POST", input), signal });
  const reader = res.body!.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) throw new Error("The connection dropped before the analysis finished. Try again.");
    buffer += value;
    const lines = buffer.split("\n");
    buffer = lines.pop()!; // may be half a line
    for (const line of lines) {
      const event: Event = JSON.parse(line);
      if (event.type === "step") onStep(event.message);
      if (event.type === "error") throw new Error(event.message);
      if (event.type === "result") return event.pack;
    }
  }
}

export function download(name: string, text: string) {
  const url = URL.createObjectURL(new Blob([text], { type: "text/plain;charset=utf-8" }));
  const a = Object.assign(document.createElement("a"), { href: url, download: name });
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
