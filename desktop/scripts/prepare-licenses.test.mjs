import assert from "node:assert/strict";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import os from "node:os";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";
import { ADDED_TEXTS, licenseList, shippedPackages } from "./prepare-licenses.mjs";

const repo = fileURLToPath(new URL("../../", import.meta.url));
const licenses = path.join(repo, "bionodulo", "licenses");

/** A small registry on disk and what `cargo metadata` says about it. */
function example(t, packages) {
  const root = mkdtempSync(path.join(os.tmpdir(), "bionodulo-licenses-"));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  const described = Object.entries(packages).map(([name, { files = {}, deps, ...fields }]) => {
    mkdirSync(path.join(root, name));
    for (const [file, text] of Object.entries(files)) {
      mkdirSync(path.dirname(path.join(root, name, file)), { recursive: true });
      writeFileSync(path.join(root, name, file), text);
    }
    return { id: name, name, version: "1.0.0", authors: [], manifest_path: path.join(root, name, "Cargo.toml"), ...fields };
  });
  const nodes = Object.entries(packages).map(([id, { deps = {} }]) => ({
    id,
    deps: Object.entries(deps).map(([pkg, kinds]) => ({ pkg, dep_kinds: kinds.map((kind) => ({ kind, target: null })) })),
  }));
  return { packages: described, resolve: { root: "app", nodes } };
}

test("the list holds what is linked into the program, and no build or test package", (t) => {
  const metadata = example(t, {
    app: { deps: { direct: [null], builder: ["build"], checker: ["dev"], both: ["build", null] } },
    direct: { deps: { indirect: [null] } },
    indirect: { deps: { direct: [null] } },
    both: {},
    builder: { deps: { "of-the-builder": [null] } },
    "of-the-builder": {},
    checker: {},
  });
  assert.deepEqual(shippedPackages(metadata).map(({ name }) => name).sort(), ["both", "direct", "indirect"]);
});

test("each package has its license, copyright line and source, and a shared text stands once", (t) => {
  const apache = "Apache License\n```\nVersion 2.0";
  const { packages } = example(t, {
    zeta: {
      license: "MIT OR Apache-2.0",
      authors: ["Ann Example <ann@example.org>", "The Zeta | Developers"],
      files: { "LICENSE-MIT": "Copyright (c) 2020 Ann\r\nPermission\r\n", "LICENSE-APACHE": apache, "license.rs": "fn main() {}" },
    },
    alpha: { license: "Apache-2.0", files: { "license-apache-2.0": `${apache}\n`, NOTICE: "Alpha, by Bo", "third_party/fiat/LICENSE": "Copyright Fiat", "README.md": "no license" } },
    odd: { license: null, license_file: "TERMS", files: { TERMS: "Terms of odd" } },
  });
  const list = licenseList(packages, licenses);
  assert.match(list, /^\| alpha \| 1\.0\.0 \| Apache-2\.0 \|  \| https:\/\/crates\.io\/crates\/alpha\/1\.0\.0 \|$/m);
  assert.match(list, /^\| zeta \| 1\.0\.0 \| MIT OR Apache-2\.0 \| Ann Example, The Zeta \\\| Developers \|/m);
  assert.match(list, /^\| odd \| 1\.0\.0 \| see the text \|/m);
  assert.ok(list.includes("### zeta 1.0.0\n\n`````text\nCopyright (c) 2020 Ann\nPermission\n`````"));
  assert.ok(list.includes(`### alpha 1.0.0, zeta 1.0.0\n\n\`\`\`\`\`text\n${apache}\n\`\`\`\`\``));
  assert.ok(list.includes("Alpha, by Bo") && list.includes("Copyright Fiat") && list.includes("Terms of odd"));
  assert.ok(!list.includes("ann@example.org") && !list.includes("fn main") && !list.includes("\r"));
  assert.equal(list.split(apache).length, 2);
});

test("a package without a text stops the build, unless its text lies in bionodulo/licenses", (t) => {
  const { packages } = example(t, {
    silent: { license: "MIT", repository: "https://example.org/silent" },
    "webview2-com-sys": { license: "MIT" },
  });
  assert.throws(() => licenseList(packages, licenses), /no license text:\n {2}silent 1\.0\.0 \(MIT, https:\/\/example\.org\/silent\)\n/);
  const list = licenseList(packages.slice(1), licenses);
  assert.match(list, /Copyright \(c\) 2021 Bill Avery/);
  assert.match(list, /Copyright \(C\) Microsoft Corporation/);
});

test("the added texts belong to packages in the lock and lie in the folder", () => {
  const locked = new Set([...readFileSync(path.join(repo, "desktop/src-tauri/Cargo.lock"), "utf8").matchAll(/^name = "(.+)"$/gm)].map((m) => m[1]));
  assert.deepEqual(Object.keys(ADDED_TEXTS).filter((name) => !locked.has(name)), []);
  for (const file of Object.values(ADDED_TEXTS).flat()) assert.ok(existsSync(path.join(licenses, file)), file);
});

test("the build writes the list after it has staged the backend", () => {
  const { scripts } = JSON.parse(readFileSync(path.join(repo, "desktop/package.json"), "utf8"));
  const steps = scripts["prepare:assets"].split(" && ");
  assert.ok(steps.indexOf("node scripts/prepare-licenses.mjs") > steps.indexOf("npm run prepare:backend"));
  assert.ok(steps.includes("npm run prepare:backend"));
});
