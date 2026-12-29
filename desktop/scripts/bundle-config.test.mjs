// Checks of tauri.conf.json that no build on this machine can show: what the
// app embeds from frontend/, and the installer strings that warn about the
// uninstaller of old versions.
import assert from "node:assert/strict";
import { existsSync, readFileSync, readdirSync } from "node:fs";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

const desktop = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const tauriDir = path.join(desktop, "src-tauri");
const config = JSON.parse(readFileSync(path.join(tauriDir, "tauri.conf.json"), "utf8"));
const nsis = config.bundle.windows.nsis;

// Every LangString the installer template of @tauri-apps/cli 2.11.4 and its
// utils.nsh read. A language file without one of them shows an empty text.
const TEMPLATE_STRINGS = [
  "addOrReinstall", "alreadyInstalled", "alreadyInstalledLong", "appRunning", "appRunningOkKill",
  "chooseMaintenanceOption", "choowHowToInstall", "createDesktop", "deleteAppData", "dontUninstall",
  "dontUninstallDowngrade", "failedToKillApp", "installingWebview2", "newerVersionInstalled", "older",
  "olderOrUnknownVersionInstalled", "silentDowngrades", "unableToUninstall", "uninstallApp",
  "uninstallBeforeInstalling", "unknown", "webview2AbortError", "webview2DownloadError",
  "webview2DownloadSuccess", "webview2Downloading", "webview2InstallError", "webview2InstallSuccess",
];

function langStrings(file) {
  const strings = new Map();
  for (const m of readFileSync(file, "utf8").matchAll(/^LangString (\w+) \$\{LANG_ENGLISH\} "(.*)"$/gm)) {
    strings.set(m[1], m[2]);
  }
  return strings;
}

test("the app embeds the shell pages, their scripts and stylesheet, and no test or harness file", () => {
  const frontend = path.join(desktop, "frontend");
  const pages = readdirSync(frontend).filter((name) => name.endsWith(".html"));
  const linked = pages.flatMap((page) =>
    [...readFileSync(path.join(frontend, page), "utf8").matchAll(/<(?:script src|link rel="stylesheet" href)="([^"]+)"/g)]
      .map((m) => m[1]),
  );
  const embedded = config.build.frontendDist.map((file) => path.relative(frontend, path.resolve(tauriDir, file)));
  assert.deepEqual([...embedded].sort(), [...new Set([...pages, ...linked])].sort());
  for (const name of embedded) assert.ok(existsSync(path.join(frontend, name)), name);
});

test("the installer's upgrade page tells the user how to keep local results", () => {
  assert.deepEqual(nsis.languages, ["English"]);
  const file = path.resolve(tauriDir, nsis.customLanguageFiles.English);
  const strings = langStrings(file);
  for (const name of TEMPLATE_STRINGS) assert.ok(strings.has(name), `${name} missing from ${file}`);
  const upgrade = strings.get("olderOrUnknownVersionInstalled");
  assert.match(upgrade, /Do not uninstall/);
  assert.match(upgrade, /0\.1\.1-alpha\.10/);
  assert.match(strings.get("dontUninstall"), /^Do not uninstall/);
  // The page's label is 24 dialog units high: about three lines.
  assert.ok(upgrade.length <= 230, `${upgrade.length} characters do not fit the page`);
});

test("the language file was copied from the bundler that builds the installer", () => {
  const lock = JSON.parse(readFileSync(path.join(desktop, "package-lock.json"), "utf8"));
  assert.equal(
    lock.packages["node_modules/@tauri-apps/cli"].version,
    "2.11.4",
    "the Tauri CLI moved: copy its nsis/languages/English.nsh into windows/English.nsh, keep the two " +
      "changed strings, and update TEMPLATE_STRINGS and this version",
  );
});

test("the upgrade instructions and the release check are written down", () => {
  const readme = readFileSync(path.join(desktop, "README.md"), "utf8");
  const upgrading = readme.slice(readme.indexOf("## Upgrading"));
  assert.match(upgrading, /^## Upgrading/);
  assert.match(upgrading, /Do not uninstall/);
  assert.match(upgrading, /wsl --export BioNodulo/);
  const checklist = readFileSync(path.join(desktop, "RELEASE_CHECKLIST.md"), "utf8");
  assert.match(checklist, /## First release after 0\.1\.1-alpha\.10/);
  assert.match(checklist, /Do not uninstall/);
  assert.match(checklist, /wsl --export BioNodulo/);
});
