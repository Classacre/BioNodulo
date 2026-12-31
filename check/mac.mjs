// mac.mjs <url> <template file> [...]   runs shipped templates through the engine as the editor does: install the tools, run, say how each step ended
const [url, ...names] = process.argv.slice(2); const t0 = Date.now(), at = () => Math.round((Date.now() - t0) / 1000) + " s", sleep = (s) => new Promise((r) => setTimeout(r, s * 1000));
const get = async (p, o) => { const r = await fetch(url + p, o); const t = await r.text(); if (!r.ok) throw new Error(p + " " + r.status + " " + t.slice(0, 400)); return JSON.parse(t); };
const post = (p, b) => get(p, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(b) });
for (let i = 0; i < 60; i++) { try { if ((await fetch(url + "/api/health")).ok) break; } catch { /* starting */ } await sleep(2); }
console.log(at(), "HEALTH", JSON.stringify(await get("/api/health")).slice(0, 160)); let bad = 0;
for (const name of names) { try {
  const workflow = await get("/api/workflow_templates/" + name); const look = await post("/api/manager/resolve", { workflow });
  console.log(`\n######## ${name} (${workflow.nodes.length} steps) installable ${look.installable} refused ${JSON.stringify(look.refused_tools ?? [])}`);
  const { job_id } = await post("/api/manager/ensure-workflow-env", { workflow }); let s; do { await sleep(3); s = await get("/api/manager/status/" + job_id); } while (!["completed", "failed", "cancelled"].includes(s.status)); console.log(at(), "TOOLS", s.status, s.message.slice(0, 500)); if (s.status !== "completed") { bad++; continue; }
  const { run_id } = await post("/api/runs", { workflow, name: workflow.name }); let r; for (let i = 0; i < 400; i++) { r = await get("/api/runs/" + run_id); if (["completed", "failed", "error", "cancelled"].includes(r.status)) break; await sleep(3); }
  const counts = {}; for (const n of r.node_statuses ?? []) counts[n.status] = (counts[n.status] ?? 0) + 1; console.log(at(), "RUN", r.status, JSON.stringify(counts)); if (r.status !== "completed") bad++;
  for (const n of r.node_statuses ?? []) if (!["completed", "skipped", "cached"].includes(n.status)) console.log("   ", n.type, n.status, String(n.error ?? "").slice(0, 300), " ...... ", String(n.error ?? "").slice(-1800));
} catch (e) { bad++; console.log("ERROR", name, e.message); } }
console.log(at(), bad ? `NOT RIGHT: ${bad}` : "ALL RIGHT");
