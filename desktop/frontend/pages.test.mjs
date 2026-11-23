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

test("setup on Windows installs the engine again into a distribution that is already there", async () => {
  for (const [status, expected] of [
    [{ requiresWsl: true, state: "ready", userFixable: true, enabled: false }, true],
    [{ requiresWsl: true, state: "distro-missing", userFixable: true, enabled: false }, true],
    [{ requiresWsl: false, state: "ready", userFixable: true, enabled: true }, false],
  ]) {
    const page = loadPage("first-run", {
      commands: {
        run_setup: () => ({ success: true }),
        get_local_execution_status: () => status,
        setup_local_execution: () => null,
      },
    });
    await flush();
    await Promise.all(page.$("start").click());
    await flush();
    assert.equal(page.commandsCalled().includes("setup_local_execution"), expected, JSON.stringify(status));
    assert.equal(page.$("doneTitle").textContent, "Setup complete");
  }
});
