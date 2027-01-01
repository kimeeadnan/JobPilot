// Forwards /api/* to the FastAPI server, so the browser only ever talks to one origin (no CORS).
// API_URL is read per request, so one Docker image works anywhere.

const FORWARDED = ["content-type", "cookie", "x-gemini-key", "x-session-id"];

async function proxy(request: Request): Promise<Response> {
  const { pathname, search, protocol } = new URL(request.url);
  const base = process.env.API_URL ?? "http://127.0.0.1:8000";

  const headers = new Headers();
  for (const name of FORWARDED) {
    const value = request.headers.get(name);
    if (value) headers.set(name, value);
  }

  // Lets the API mark the login cookie as https-only.
  headers.set("x-forwarded-proto", request.headers.get("x-forwarded-proto") ?? protocol.replace(":", ""));

  try {
    const upstream = await fetch(base + pathname + search, {
      method: request.method,
      headers,
      body: request.body,
      signal: request.signal, // closing the tab stops the analysis
      cache: "no-store",
      duplex: "half", // required to stream a request body; missing from the DOM types
    } as RequestInit);
    const reply = new Headers({
      "content-type": upstream.headers.get("content-type") ?? "application/json",
      "cache-control": "no-store, no-transform", // no-transform: compression would delay live steps
    });
    for (const cookie of upstream.headers.getSetCookie()) reply.append("set-cookie", cookie);
    return new Response(upstream.body, { status: upstream.status, headers: reply });
  } catch {
    return Response.json({ detail: "The JobPilot API isn't responding. Is it running?" }, { status: 502 });
  }
}

export { proxy as GET, proxy as POST, proxy as PATCH, proxy as DELETE };
