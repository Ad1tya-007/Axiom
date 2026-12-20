/**
 * API smoke for the wired UI. Browser clicks are covered separately when a browser is available.
 * Run from the frontend directory after the API is up:
 *   node tests/smoke.mjs
 */
import crypto from "node:crypto";

const base = (process.env.NEXT_PUBLIC_API_BASE ?? "http://127.0.0.1:8000").replace(/\/+$/, "");

function extractCookieHeader(response) {
  const cookies =
    typeof response.headers.getSetCookie === "function"
      ? response.headers.getSetCookie()
      : [response.headers.get("set-cookie")].filter(Boolean);
  return cookies.map((entry) => entry.split(";")[0]).join("; ");
}

async function main() {
  const health = await fetch(`${base}/health`).then((response) => response.json());
  if (health.demoMode !== true || health.provider !== "demo") {
    throw new Error(`expected demo health, got ${JSON.stringify(health)}`);
  }

  const suffix = crypto.randomBytes(6).toString("hex");
  const email = `smoke-${suffix}@example.test`;
  const password = `smoke-${crypto.randomBytes(12).toString("hex")}`;

  const signup = await fetch(`${base}/api/auth/signup`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ email, password, name: "Smoke Tester" }),
  });
  if (signup.status !== 201) {
    throw new Error(`signup failed ${signup.status}`);
  }
  const cookie = extractCookieHeader(signup);
  if (!cookie.includes("axiom_session=")) {
    throw new Error("missing axiom_session cookie after signup");
  }

  const created = await fetch(`${base}/api/runs`, {
    method: "POST",
    headers: {
      "content-type": "application/json",
      cookie,
    },
    body: JSON.stringify({
      question: "How does Postgres replay a WAL record after a crash?",
      config: { depth: "standard", sources: "primary", budget: "standard" },
    }),
  });
  if (created.status !== 201) throw new Error(`create failed ${created.status}`);
  const run = await created.json();
  if (!run.id || run.id.startsWith("run_")) throw new Error("run id is not from the API");

  const listed = await fetch(`${base}/api/runs`, { headers: { cookie } }).then((response) =>
    response.json(),
  );
  if (!listed.runs.some((item) => item.id === run.id)) throw new Error("new run missing from the list");
  if (listed.runs.some((item) => item.id === "run_2b80d4")) throw new Error("fixture run leaked into the API list");

  const evaluations = await fetch(`${base}/api/evaluations/results`, { headers: { cookie } });
  if (evaluations.status !== 403) {
    throw new Error(`expected 403 on /api/evaluations/results for regular user, got ${evaluations.status}`);
  }

  const ticketResp = await fetch(`${base}/api/runs/${run.id}/events-ticket`, {
    method: "POST",
    headers: { cookie },
  });
  if (ticketResp.status !== 200) {
    throw new Error(`events-ticket failed ${ticketResp.status}`);
  }
  const ticketPayload = await ticketResp.json();
  if (!ticketPayload.ticket) throw new Error("events-ticket missing ticket field");

  console.log(`smoke ok ${run.id} demo=${health.demoMode} provider=${health.provider}`);
}

main().catch((error) => {
  console.error(error);
  process.exit(1);
});
