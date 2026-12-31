// edge.mjs <data folder> <shots>   opens the installed app's own editor in Edge (the engine of its window), drops a workflow on it, runs it, opens the result
import { readFileSync, mkdirSync } from "node:fs"; import { chromium } from "playwright-core";
const [dir, shots] = process.argv.slice(2); mkdirSync(shots, { recursive: true }); const { url } = JSON.parse(readFileSync(dir + "/backend.json", "utf8"));
const b = await chromium.launch({ channel: process.platform === "win32" ? "msedge" : "chrome" }); const page = await b.newPage({ viewport: { width: 1440, height: 900 } }); const errors = []; page.on("pageerror", (e) => errors.push(e.message));
const shot = (n) => page.screenshot({ path: `${shots}/${n}.png` }), sleep = (s) => page.waitForTimeout(s * 1000);
await page.goto(url); await page.waitForSelector(".react-flow__pane", { timeout: 60000 }); await sleep(3);
const badge = page.locator("button", { hasText: /^\d+$/ }).first(); try { await badge.click({ timeout: 4000 }); await sleep(2); await shot("ui-0-badge"); console.log("BADGE", (await page.locator("aside, [role=dialog], [role=region], [class*=panel]").allInnerTexts()).join(" // ").replace(/\s+/g, " ").slice(0, 900)); await badge.click({ timeout: 2000 }).catch(() => {}); } catch (e) { console.log("BADGE none", e.message.slice(0, 80)); }
const up = await page.evaluate(async () => { const o = {}; for (const [n, t] of [["genes.csv", "gene,counts\nTrp53,120\nBrca1,85\nMyc,240\n"], ["seqs.fasta", ">a\nACGTACGT\n>b\nGGGCCC\n"]]) { const f = new FormData(); f.append("file", new Blob([t]), n); f.append("subdir", "data"); o[n] = (await (await fetch("/api/workspace/upload", { method: "POST", body: f })).json()).path; } return o; }); console.log("UPLOADED", JSON.stringify(up));
const wf = { version: "1.0", app: "BioNodulo", name: "Packaged check", nodes: [
  { id: "in", type: "input_file", position: [80, 100], params: { file: up["genes.csv"], source: "auto" } }, { id: "fa", type: "input_fasta", position: [80, 420], params: {} },
  { id: "bar", type: "bar_chart", position: [460, 100], params: { x_column: "gene", y_column: "counts" } }],
  edges: [{ id: "e1", from: { node: "in", output: "file" }, to: { node: "bar", input: "table" } }], groups: [] };
if (process.env.SEQKIT !== "1") wf.nodes = wf.nodes.filter((n) => n.id !== "fa");
await page.evaluate((w) => { const t = new DataTransfer(); t.items.add(new File([JSON.stringify(w)], "Packaged check.json", { type: "application/json" })); const e = document.querySelector(".react-flow__pane"); for (const k of ["dragenter", "dragover", "drop"]) e.dispatchEvent(new DragEvent(k, { bubbles: true, cancelable: true, dataTransfer: t, clientX: 700, clientY: 400 })); }, wf);
await sleep(4); console.log("STEPS ON THE CANVAS", await page.locator(".react-flow__node").count()); await shot("ui-1-opened");
try { await page.getByRole("button", { name: /^Run workflow/ }).first().click({ timeout: 8000 }); await page.waitForFunction(() => [...document.querySelectorAll(".react-flow__node img")].some((i) => i.naturalWidth > 50), null, { timeout: 90000 }); console.log("PICTURE ON THE STEP yes"); } catch (e) { console.log("PICTURE ON THE STEP no:", e.message.slice(0, 200)); }
await sleep(2); await shot("ui-2-ran");
try { await page.locator(".react-flow__node", { hasText: "Bar Chart" }).locator(".bio-node-eye").first().click({ timeout: 5000 }); await sleep(2); await shot("ui-3-eye"); console.log("EYE opened"); } catch (e) { console.log("EYE", e.message.slice(0, 120)); }
console.log("PAGE ERRORS", errors.length, errors.slice(0, 3).join(" | ")); await b.close();
