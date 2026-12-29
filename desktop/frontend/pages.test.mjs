import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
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

// ---- light and dark ----

/** The declarations of the first `selector { … }` in `css`, by property. */
function rule(css, selector) {
  const at = css.indexOf(`${selector} {`);
  assert.ok(at >= 0, `no rule for ${selector}`);
  const body = css.slice(css.indexOf("{", at) + 1, css.indexOf("}", at));
  return Object.fromEntries([...body.matchAll(/([\w-]+):\s*([^;]+);/g)].map((m) => [m[1], m[2].trim()]));
}

/** What follows the first `@media (prefers-color-scheme: <scheme>)`. */
function underScheme(css, scheme) {
  const at = css.indexOf(`@media (prefers-color-scheme: ${scheme})`);
  assert.ok(at >= 0, `nothing follows a ${scheme} system`);
  return css.slice(at);
}

const theme = readPage("theme.css");
const LIGHT = rule(theme, ":root");
const COLOURS = { light: LIGHT, dark: { ...LIGHT, ...rule(underScheme(theme, "dark"), ":root") } };

function luminance(hex) {
  assert.match(hex ?? "", /^#[0-9a-f]{6}$/i);
  const [r, g, b] = [1, 3, 5].map((i) => {
    const c = parseInt(hex.slice(i, i + 2), 16) / 255;
    return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

function contrast(a, b) {
  const [light, dark] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (light + 0.05) / (dark + 0.05);
}

test("every page takes its colours from the stylesheet that follows the system", () => {
  assert.equal(LIGHT["color-scheme"], "light dark", "scroll bars and fields follow as well");
  for (const page of pages) {
    const html = readPage(page);
    assert.match(html, /<link rel="stylesheet" href="theme\.css" \/>\s*<style>/, page);
    const style = html.slice(html.indexOf("<style>"), html.indexOf("</style>"));
    assert.doesNotMatch(style, /#[0-9a-f]{3,8}\s*[;,)]|rgba?\(|hsla?\(|color-scheme/i, `${page} has a colour of its own`);
    for (const [, name] of style.matchAll(/var\(--([\w-]+)\)/g)) assert.ok(`--${name}` in LIGHT, `${page}: --${name}`);
  }
  for (const name of Object.keys(LIGHT).filter((name) => name.startsWith("--"))) {
    assert.notEqual(COLOURS.dark[name], LIGHT[name], `${name} is the same on a light and a dark system`);
  }
});

test("the pages, the window before them and the editor's start screen share their ground", () => {
  const startScreen = readFileSync(path.join(here, "../../web/index.html"), "utf8");
  const shell = readFileSync(path.join(here, "../src-tauri/src/main_window.rs"), "utf8");
  const start = { dark: rule(startScreen, "#bn-boot"), light: rule(underScheme(startScreen, "light"), "#bn-boot") };
  for (const scheme of ["light", "dark"]) {
    const { "--canvas": canvas, "--text": text } = COLOURS[scheme];
    assert.equal(start[scheme].background, canvas, scheme);
    assert.equal(start[scheme].color, text, scheme);
    const painted = shell.match(new RegExp(`const ${scheme.toUpperCase()}_GROUND: Color = Color\\((\\d+), (\\d+), (\\d+), 255\\)`));
    assert.ok(painted, `main_window.rs names no ground for a ${scheme} system`);
    const hex = `#${painted.slice(1).map((c) => Number(c).toString(16).padStart(2, "0")).join("")}`;
    assert.equal(hex, canvas, scheme);
  }
});

test("text passes WCAG AA on what it stands on, light and dark", () => {
  const PAIRS = {
    "--text": ["--canvas", "--surface", "--surface-2"],
    "--text-2": ["--canvas", "--surface", "--surface-2"],
    "--muted": ["--canvas", "--surface", "--surface-3"],
    "--accent-contrast": ["--accent"],
    "--danger": ["--canvas", "--surface", "--surface-2", "--danger-soft"],
    "--success": ["--surface", "--success-soft"],
    "--warning": ["--warning-soft"],
  };
  for (const [scheme, colours] of Object.entries(COLOURS)) {
    for (const [text, grounds] of Object.entries(PAIRS)) {
      for (const ground of grounds) {
        const ratio = contrast(colours[text], colours[ground]);
        assert.ok(ratio >= 4.5, `${scheme}: ${text} on ${ground} is ${ratio.toFixed(2)}`);
      }
    }
    // The focus ring and the progress bar are no text: 3 to 1.
    const ends = colours["--progress"].match(/#[0-9a-f]{6}/gi);
    for (const colour of [colours["--accent"], ...ends]) {
      for (const ground of ["--canvas", "--surface", "--surface-3"]) {
        const ratio = contrast(colour, colours[ground]);
        assert.ok(ratio >= 3, `${scheme}: ${colour} on ${ground} is ${ratio.toFixed(2)}`);
      }
    }
  }
});

test("first run has no data-directory control", () => {
  assert.doesNotMatch(readPage("first-run.html"), /dataDir|Data directory|browse/i);
  assert.doesNotMatch(readPage("first-run.js"), /select_directory|dataDirectory/);
});

test("the first-run log keeps at most 500 lines", async () => {
  const page = loadPage("first-run", { commands: {} });
  await flush();
  for (let n = 1; n <= 520; n++) page.emit("setup:log", { line: `uv line ${n}` });
  const log = page.$("log").childNodes;
  assert.equal(log.length, 500);
  assert.equal(log[0].textContent, "uv line 21\n");
});

test("setup on Windows builds one environment: the Linux one when local execution can be set up", async () => {
  for (const [status, expected] of [
    // A distribution that is already there gets the engine installed again.
    [{ requiresWsl: true, state: "ready", userFixable: true, enabled: false }, ["setup_local_execution"]],
    [{ requiresWsl: true, state: "distro-missing", userFixable: true, enabled: false }, ["setup_local_execution"]],
    [{ requiresWsl: true, state: "engine-missing", userFixable: true, enabled: true }, ["setup_local_execution"]],
    [{ requiresWsl: false, state: "ready", userFixable: true, enabled: true }, ["run_setup"]],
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
    const installs = page.commandsCalled().filter((c) => c === "run_setup" || c === "setup_local_execution");
    assert.deepEqual(installs, expected, JSON.stringify(status));
    assert.equal(page.$("doneTitle").textContent, "Setup complete");
  }
});
