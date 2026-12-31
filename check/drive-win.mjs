// drive-win.mjs <program.exe> <shots folder> <first|again>   starts the installed app and uses its real window through WebView2's debugging port
import { spawn } from "node:child_process"; import { mkdirSync } from "node:fs"; import { chromium } from "playwright-core";
const [exe, shots, mode = "first"] = process.argv.slice(2); mkdirSync(shots, { recursive: true });
const t0 = Date.now(), at = () => Math.round((Date.now() - t0) / 1000) + " s", sleep = (s) => new Promise((r) => setTimeout(r, s * 1000));
spawn(exe, [], { detached: true, stdio: "ignore", env: { ...process.env, WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS: "--remote-debugging-port=9333 --remote-allow-origins=*" } }).unref();
let b; for (let i = 0; i < 60 && !b; i++) { try { b = await chromium.connectOverCDP("http://127.0.0.1:9333"); } catch { await sleep(2); } }
if (!b) { console.log("NO WINDOW TO TALK TO"); process.exit(1); }
const page = () => b.contexts()[0].pages()[0]; const shot = async (n) => { try { await page().screenshot({ path: `${shots}/${mode}-${n}.png` }); } catch (e) { console.log("no picture", n, e.message.slice(0, 80)); } };
await sleep(3); console.log("WINDOW after", at(), page().url());
let last = "", clicked = false, shotInstall = false;
const step = () => page().evaluate(() => ({ url: location.href, step: document.querySelector(".step.active")?.id ?? "", text: (document.querySelector(".step.active")?.innerText ?? "").replace(/\s+/g, " ").slice(0, 260), phase: document.querySelector("#phase")?.textContent ?? "" })).catch(() => null);
while ((Date.now() - t0) / 1000 < 1500) {
  const s = await step(); if (!s) { await sleep(1); continue; }
  if (s.url.startsWith("http://127.0.0.1")) break;
  const say = s.step === "step-install" ? s.phase : s.step + " " + s.text; if (say !== last) { console.log(at().padStart(6), say || s.url); last = say; }
  if (s.step === "step-welcome" && !clicked) { await shot("1-welcome"); await page().click("#start"); clicked = true; }
  if (s.step === "step-install" && !shotInstall && (Date.now() - t0) > 20000) { shotInstall = true; await shot("2-setup"); }
  if (s.step === "step-local") { await shot("3-local-problem"); await page().click("#skipLocal"); }
  if (s.step === "step-done") { await shot("4-done"); if (await page().isVisible("#launch")) await page().click("#launch"); else { console.log("SETUP FAILED"); console.log((await page().textContent("#log")).slice(-3000)); process.exit(1); } }
  if (s.url.includes("error.html")) { await shot("error"); console.log("ERROR PAGE", (await page().innerText("body")).slice(0, 1500)); process.exit(1); }
  await sleep(1);
}
const errors = []; page().on("pageerror", (e) => errors.push(e.message));
await page().waitForSelector(".react-flow__pane", { timeout: 90000 }); await sleep(5); console.log("EDITOR after", at(), page().url()); await shot("5-editor");
if (mode === "first") {
  // the person drops a saved workflow on the canvas and presses Run
  const wf = { version: "1.0", app: "BioNodulo", name: "Packaged check", nodes: [
    { id: "in", type: "input_file", position: [80, 100], params: { file: "data/genes.csv", source: "auto" } },
    { id: "bar", type: "bar_chart", position: [460, 100], params: { x_column: "gene", y_column: "counts" } }],
    edges: [{ id: "e1", from: { node: "in", output: "file" }, to: { node: "bar", input: "table" } }], groups: [] };
  await page().evaluate(async () => { const f = new FormData(); f.append("file", new Blob(["gene,counts\nTrp53,120\nBrca1,85\nMyc,240\n"]), "genes.csv"); f.append("subdir", "data"); await fetch("/api/workspace/upload", { method: "POST", body: f }); });
  await page().evaluate((w) => { const t = new DataTransfer(); t.items.add(new File([JSON.stringify(w)], "Packaged check.json", { type: "application/json" })); const e = document.querySelector(".react-flow__pane"); for (const k of ["dragenter", "dragover", "drop"]) e.dispatchEvent(new DragEvent(k, { bubbles: true, cancelable: true, dataTransfer: t, clientX: 700, clientY: 400 })); }, wf);
  await sleep(4); console.log("STEPS ON THE CANVAS", await page().locator(".react-flow__node").count()); await shot("6-opened");
  try {
    await page().getByRole("button", { name: /^Run workflow/ }).first().click({ timeout: 8000 });
    await page().waitForFunction(() => [...document.querySelectorAll(".react-flow__node img")].some((i) => i.naturalWidth > 50), null, { timeout: 90000 });
    console.log("PICTURE ON THE STEP yes");
  } catch (e) { console.log("PICTURE ON THE STEP no:", e.message.slice(0, 200)); }
  await sleep(2); await shot("7-ran");
}
console.log("PAGE ERRORS", errors.length, errors.slice(0, 3).join(" | ")); await b.close(); process.exit(0);
