/**
 * API smoke for the wired UI. Browser clicks are covered separately when a browser is available.
 * Run from the frontend directory after the API is up:
 *   node tests/smoke.mjs
 */
const base = process.env.NEXT_PUBLIC_API_BASE ?? "http://127.0.0.1:8000";

async function main() {
  const health = await fetch(`${base}/health`).then((response) => response.json());
  if (health.demoMode !== true || health.provider !== "demo") {
    throw new Error(`expected demo health, got ${JSON.stringify(health)}`);
  }
  const created = await fetch(`${base}/api/runs`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({
      question: "How does Postgres replay a WAL record after a crash?",
      config: { depth: "standard", sources: "primary", budget: "standard" },
    }),
  });
  if (created.status !== 201) throw new Error(`create failed ${created.status}`);
  const run = await created.json();
  if (!run.id || run.id.startsWith("run_")) throw new Error("run id is not from the API");
  const listed = await fetch(`${base}/api/runs`).then((response) => response.json());
  if (!listed.runs.some((item) => item.id === run.id)) throw new Error("new run missing from the list");
  if (listed.runs.some((item) => item.id === "run_2b80d4")) throw new Error("fixture run leaked into the API list");
  const evaluations = await fetch(`${base}/api/evaluations/results`).then((response) => response.json());
  const text = JSON.stringify(evaluations);
  for (const sample of ["17 / 20", "Six fixture windows", "17 of 22"]) {
    if (text.includes(sample)) throw new Error(`sample copy leaked: ${sample}`);
  }
  console.log(`smoke ok ${run.id} demo=${health.demoMode} provider=${health.provider}`);
}

main().catch((error) => {
  console.error(error);
  process.exit(1);
});
