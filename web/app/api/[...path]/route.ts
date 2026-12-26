// Forwards /api/* to the NightWatch API at runtime, so one image works in every environment.
const TARGET = process.env.NIGHTWATCH_URL ?? "http://localhost:8000";
export const dynamic = "force-dynamic";

async function forward(req: Request) {
  const { pathname, search } = new URL(req.url);
  const headers = new Headers();
  for (const h of ["content-type", "x-approver-token", "accept"]) {
    const v = req.headers.get(h);
    if (v) headers.set(h, v);
  }
  try {
    const res = await fetch(TARGET + pathname + search, {
      method: req.method,
      headers,
      body: req.method === "GET" ? undefined : await req.text(),
      signal: req.signal,
      cache: "no-store",
    });
    return new Response(res.body, {
      status: res.status,
      headers: { "content-type": res.headers.get("content-type") ?? "application/json", "cache-control": "no-cache, no-transform" },
    });
  } catch {
    return Response.json({ detail: "NightWatch API is not reachable" }, { status: 502 });
  }
}
export { forward as GET, forward as POST };
