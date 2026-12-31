// talk.mjs <data folder> <seconds to wait>   waits for the installed app's backend, asks its version, runs a table and a chart, and checks both results
import { existsSync, readFileSync, writeFileSync, mkdirSync } from "node:fs";
import path from "node:path";
const [dir, wait = "600"] = process.argv.slice(2), file = path.join(dir, "backend.json"), t0 = Date.now();
const sleep = (s) => new Promise((r) => setTimeout(r, s * 1000)), since = () => ((Date.now() - t0) / 1000).toFixed(0) + " s";
let info; while (!info) {
  if ((Date.now() - t0) / 1000 > +wait) { console.log("NO BACKEND after " + since()); process.exit(1); }
  if (existsSync(file)) { try { const j = JSON.parse(readFileSync(file, "utf8")); if ((await fetch(j.url + "/api/health")).ok) info = j; } catch { /* still starting */ } }
  if (!info) await sleep(3);
}
const get = async (p, o) => { const r = await fetch(info.url + p, o); const t = await r.text(); if (!r.ok) throw new Error(p + " " + r.status + " " + t.slice(0, 300)); return JSON.parse(t); };
console.log("BACKEND after " + since(), JSON.stringify({ app_version: info.app_version, url: info.url }));
const health = await get("/api/health"); console.log("HEALTH", JSON.stringify(health).slice(0, 300));
const oi = await get("/api/object_info"); console.log("STEPS", Object.keys(oi.nodes ?? oi).length);
const root = (await get("/api/workspace/root")).root; console.log("WORKSPACE", root);
const form = new FormData(); form.append("file", new Blob(["gene,counts\nTrp53,120\nBrca1,85\nMyc,240\n"]), "genes.csv"); form.append("subdir", "data");
const up = await get("/api/workspace/upload", { method: "POST", body: form });
const wf = { version: "1.0", app: "BioNodulo", name: "Packaged check", nodes: [
  { id: "in", type: "input_file", position: [80, 100], params: { file: up.path, source: "auto" } },
  { id: "bar", type: "bar_chart", position: [460, 100], params: { x_column: "gene", y_column: "counts" } }],
  edges: [{ id: "e1", from: { node: "in", output: "file" }, to: { node: "bar", input: "table" } }], groups: [] };
const run = await get("/api/runs", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ workflow: wf, name: "packaged-check" }) });
let r; for (let i = 0; i < 60; i++) { r = await get("/api/runs/" + run.run_id); if (["completed", "failed", "error", "cancelled"].includes(r.status)) break; await sleep(2); }
console.log("RUN", r.status, JSON.stringify(r.previews ?? {}).slice(0, 300));
const png = r.previews?.bar && (await fetch(`${info.url}/api/previews/${run.run_id}/bar?path=${encodeURIComponent(r.previews.bar)}`)); const bytes = png ? new Uint8Array(await png.arrayBuffer()) : [];
console.log("CHART", bytes.length, "bytes, PNG:", bytes[1] === 80 && bytes[2] === 78);
process.exit(r.status === "completed" && bytes.length > 2000 && info.app_version === process.env.WANT ? 0 : 1);
