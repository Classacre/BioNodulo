// a3.mjs <data folder> <shots>   the top bar and History in the installed app's own editor, wide and narrow
import { readFileSync, mkdirSync } from "node:fs"; import { chromium } from "playwright-core";
const [dir, shots] = process.argv.slice(2); mkdirSync(shots, { recursive: true }); const { url, app_version } = JSON.parse(readFileSync(dir + "/backend.json", "utf8"));
const b = await chromium.launch({ channel: process.platform === "win32" ? "msedge" : "chrome" }); let good = false;
try {
  const page = await b.newPage({ viewport: { width: 1440, height: 900 } }); await page.goto(url); await page.waitForSelector(".topbar .run-split-toggle", { timeout: 60000 }); await page.waitForTimeout(4000);
  const label = await page.locator(".topbar .brand small").innerText(), old = await page.locator(".runs-button, .cloud-account-credits").count();
  await page.locator(".run-split-toggle").click(); const last = page.getByRole("menuitem").last(), line = await last.innerText(); await page.screenshot({ path: `${shots}/a3-menu.png` }); await last.click(); await page.waitForTimeout(2500);
  const title = await page.locator(".runs-drawer-title").innerText(), rows = await page.locator(".run-row").count(); await page.screenshot({ path: `${shots}/a3-history.png` });
  await page.setViewportSize({ width: 700, height: 760 }); await page.waitForTimeout(1500); const widths = await page.locator(".run-row .queue-run-name").evaluateAll(all => all.map(x => Math.round(x.getBoundingClientRect().width))); await page.screenshot({ path: `${shots}/a3-narrow.png` });
  good = label === app_version && old === 0 && /^History/.test(line) && title === "History" && rows > 0 && widths.every(w => w > 100);
  console.log("TOP BAR", JSON.stringify({ label, app_version, oldButtons: old, line: line.replace(/\s+/g, " "), title, rows, nameWidths: widths.slice(0, 6) }));
} catch (e) { console.log("TOP BAR failed", e.message.slice(0, 200)); }
console.log("TOP BAR AND HISTORY", good ? "good" : "NOT GOOD"); await b.close();
