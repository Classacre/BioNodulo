import assert from "node:assert/strict";
import { readdirSync } from "node:fs";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";
import { flush, loadPage, readPage } from "./page-harness.mjs";

const here = path.dirname(fileURLToPath(import.meta.url));
const pages = readdirSync(here).filter((name) => name.endsWith(".html"));

test("no page uses an inline event handler (the CSP blocks them)", () => {
  assert.ok(pages.length >= 3, pages.join(", "));
  for (const page of pages) {
    const html = readPage(page);
    assert.doesNotMatch(html, /<[^>]*\son[a-z]+\s*=/i, `${page} has an inline handler`);
    assert.doesNotMatch(html, /<script(?![^>]*\ssrc=)[^>]*>/i, `${page} has an inline script`);
  }
});

test("first run has no data-directory control", () => {
  assert.doesNotMatch(readPage("first-run.html"), /dataDir|Data directory|browse/i);
  assert.doesNotMatch(readPage("first-run.js"), /select_directory|dataDirectory/);
});

test("the first-run log keeps at most 500 lines", async () => {
  const page = loadPage("first-run", { commands: {} });
  await flush();
  for (let n = 1; n <= 520; n++) page.emit("setup:progress", { phase: "deps", message: `uv line ${n}` });
  const log = page.$("log").childNodes;
  assert.equal(log.length, 500);
  assert.equal(log[0].textContent, "uv line 21\n");
});
