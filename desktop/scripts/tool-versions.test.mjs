// The versions of the tools that end up in the installer. The fetch scripts
// start downloading when they are imported, so they are read as text.
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const python = await readFile(path.join(here, "prepare-python.mjs"), "utf8");
const cloudflared = await readFile(path.join(here, "prepare-cloudflared.mjs"), "utf8");

/** The object literal `const <name> = { ... };` holds. */
function table(source, name) {
  const literal = source.match(new RegExp(`^const ${name} = (\\{[\\s\\S]*?^\\});`, "m"));
  assert.ok(literal, `${name} not found`);
  return new Function(`return ${literal[1]};`)();
}

/** The strings the array `const <name> = [ ... ];` holds. */
function list(source, name) {
  const literal = source.match(new RegExp(`^const ${name} = (\\[[\\s\\S]*?^\\]);`, "m"));
  assert.ok(literal, `${name} not found`);
  return new Function(`return ${literal[1]};`)();
}

function defaultOf(source, variable) {
  const value = source.match(new RegExp(`process\\.env\\.${variable} \\|\\|\\s*"([^"]+)"`));
  assert.ok(value, `no default for ${variable}`);
  return value[1];
}

function atLeast(version, minimum) {
  const [have, need] = [version, minimum].map((text) => text.split(".").map(Number));
  const part = need.findIndex((value, index) => have[index] !== value);
  assert.ok(part === -1 || have[part] > need[part], `${version} is older than ${minimum}`);
}

/** Each release in the table is in use, and each of its files has a checksum. */
function assertCovers(checksums, expected) {
  assert.deepEqual(Object.keys(checksums).sort(), Object.keys(expected).sort());
  for (const [release, files] of Object.entries(expected)) {
    assert.deepEqual(Object.keys(checksums[release]).sort(), [...files].sort(), release);
    for (const [file, sha256] of Object.entries(checksums[release])) {
      assert.match(sha256, /^[0-9a-f]{64}$/, file);
    }
  }
}

const TARGETS = [
  "x86_64-pc-windows-msvc",
  "x86_64-apple-darwin",
  "aarch64-apple-darwin",
  "x86_64-unknown-linux-gnu",
  "aarch64-unknown-linux-gnu",
];

test("Python is a current 3.12 with a checksum for every build", () => {
  const version = defaultOf(python, "BIONODULO_PY_VERSION");
  const release = defaultOf(python, "BIONODULO_PBS_TAG");
  // The pruned folders, paths.rs and the cloud worker all name 3.12.
  assert.match(version, /^3\.12\.\d+$/);
  atLeast(version, "3.12.16");
  assertCovers(table(python, "PBS_SHA256"), {
    [release]: TARGETS.map((target) => `cpython-${version}+${release}-${target}-install_only.tar.gz`),
  });
});

test("the _tkinter extension is left out together with the Tcl/Tk libraries it links to", () => {
  const pruned = list(python, "PRUNE_UNUSED");
  const extensions = (platforms) =>
    platforms.map((platform) => `lib/python3.12/lib-dynload/_tkinter.cpython-312-${platform}.so`);
  for (const [suffix, platforms] of [
    ["so", ["x86_64-linux-gnu", "aarch64-linux-gnu"]],
    ["dylib", ["darwin"]],
  ]) {
    const libraries = pruned.filter((file) => /^lib\/libtcl/.test(file) && file.endsWith(`.${suffix}`));
    if (libraries.length === 0) continue;
    const missing = extensions(platforms).filter((file) => !pruned.includes(file));
    assert.deepEqual(missing, [], `${libraries.join(", ")} would be missing for these`);
  }
});

test("the _dbm extension, which holds Berkeley DB on Linux, is left out", () => {
  const pruned = list(python, "PRUNE_UNUSED");
  for (const target of TARGETS.filter((name) => name.endsWith("linux-gnu"))) {
    const [machine] = target.split("-");
    const file = `lib/python3.12/lib-dynload/_dbm.cpython-312-${machine}-linux-gnu.so`;
    assert.ok(pruned.includes(file), file);
  }
});

test("uv is current, with a checksum for every build", () => {
  const version = defaultOf(python, "BIONODULO_UV_VERSION");
  atLeast(version, "0.13.17");
  assertCovers(table(python, "UV_SHA256"), {
    [version]: TARGETS.map((target) => `uv-${target}.${target.includes("windows") ? "zip" : "tar.gz"}`),
  });
});

test("cloudflared is current, except on macOS, where newer builds need more than macOS 12", () => {
  const versions = cloudflared.match(
    /process\.env\.BIONODULO_CLOUDFLARED_VERSION \|\|\s*\(process\.platform === "darwin" \? "([^"]+)" : "([^"]+)"\)/
  );
  assert.ok(versions, "no default versions found");
  const [, macos, others] = versions;
  assert.equal(macos, "2024.12.2");
  atLeast(others, "2026.12.2");
  assertCovers(table(cloudflared, "CLOUDFLARED_SHA256"), {
    [macos]: ["cloudflared-darwin-amd64.tgz", "cloudflared-darwin-arm64.tgz"],
    [others]: ["cloudflared-windows-amd64.exe", "cloudflared-linux-amd64", "cloudflared-linux-arm64"],
  });
});
