/**
 * Write the licenses and copyright lines of the Rust packages in the desktop
 * program to bionodulo/licenses/rust.md of the staged backend:
 * node prepare-licenses.mjs [--check]
 *
 * Runs after prepare-backend.mjs, which empties the stage. The texts come from
 * the packages themselves, in cargo's registry; cargo fetches what is missing.
 * A package without a text stops the build. --check looks for that and writes
 * nothing.
 */
import { spawnSync } from "node:child_process";
import { existsSync, readdirSync, readFileSync, writeFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const desktop = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");

// Every installer holds the list of all systems, so the build for the other
// kind of Mac needs no setting of its own.
const TARGETS = [
  "x86_64-pc-windows-msvc",
  "x86_64-unknown-linux-gnu",
  "aarch64-apple-darwin",
  "x86_64-apple-darwin",
];

const objc2 = ["rust/objc2.txt"];
const unic = ["rust/unic-copyright.txt", "rust/unic.txt"];
/** Packages that bring no text, or not every text they need, and the files of bionodulo/licenses/ that hold it. */
export const ADDED_TEXTS = {
  "alloc-stdlib": ["rust/alloc-stdlib.txt"],
  block2: objc2,
  dispatch2: objc2,
  dlopen2: ["rust/dlopen2.txt"],
  dlopen2_derive: ["rust/dlopen2.txt"],
  jni: ["rust/jni.txt"],
  "jni-macros": ["rust/jni.txt"],
  "jni-sys-macros": ["rust/jni-sys-macros.txt"],
  "libappindicator-sys": ["rust/libappindicator-sys.txt"],
  objc2,
  "objc2-app-kit": objc2,
  "objc2-core-foundation": objc2,
  "objc2-core-graphics": objc2,
  "objc2-encode": objc2,
  "objc2-exception-helper": objc2,
  "objc2-foundation": objc2,
  "objc2-io-surface": objc2,
  "objc2-osa-kit": objc2,
  "objc2-web-kit": objc2,
  seahash: ["rust/seahash.txt"],
  selectors: ["rust/mpl-2.0.txt"],
  "unic-char-property": unic,
  "unic-char-range": unic,
  "unic-common": unic,
  "unic-ucd-ident": unic,
  "unic-ucd-version": unic,
  "webview2-com": ["webview2-com.txt"],
  "webview2-com-macros": ["webview2-com.txt"],
  // Links the loader of Microsoft's SDK into the Windows program.
  "webview2-com-sys": ["webview2-com.txt", "webview2-sdk.txt"],
};

const LICENSE_FILE = /^(un)?licen[sc]e|^copying|^copyright|^notice|^patents|licen[sc]e(\.\w+)?$/i;

/** The packages whose code can end up in the program: what `cargo metadata` resolves, without build and test packages. */
export function shippedPackages(metadata) {
  const packages = new Map(metadata.packages.map((pkg) => [pkg.id, pkg]));
  const nodes = new Map(metadata.resolve.nodes.map((node) => [node.id, node]));
  const seen = new Set();
  const ahead = [metadata.resolve.root];
  while (ahead.length) {
    const id = ahead.pop();
    if (seen.has(id)) continue;
    seen.add(id);
    for (const dep of nodes.get(id).deps) {
      if (dep.dep_kinds.some(({ kind }) => kind === null)) ahead.push(dep.pkg);
    }
  }
  seen.delete(metadata.resolve.root);
  return [...seen].map((id) => packages.get(id));
}

function textsOf(pkg, licensesDir) {
  const folder = path.dirname(pkg.manifest_path);
  // Deeper folders too: a package keeps the license of code it took over beside that code.
  const files = readdirSync(folder, { recursive: true, withFileTypes: true })
    .filter((entry) => entry.isFile() && LICENSE_FILE.test(entry.name) && !entry.name.endsWith(".rs"))
    .map((entry) => path.join(entry.parentPath, entry.name))
    .sort();
  const named = pkg.license_file && path.resolve(folder, pkg.license_file);
  if (named && !files.includes(named)) files.push(named);
  files.push(...(ADDED_TEXTS[pkg.name] ?? []).map((name) => path.join(licensesDir, name)));
  return files.map((file) => readFileSync(file, "utf8").replaceAll("\r\n", "\n").trim()).filter(Boolean);
}

const cell = (text) => String(text).replaceAll("|", "\\|").replaceAll("\n", " ");

/** The list as Markdown. A text that several packages share stands there once. */
export function licenseList(packages, licensesDir) {
  const byNameAndVersion = (a, b) => (`${a.name} ${a.version}` < `${b.name} ${b.version}` ? -1 : 1);
  const sorted = [...packages].sort(byNameAndVersion);
  const usedBy = new Map();
  const without = [];
  for (const pkg of sorted) {
    const texts = textsOf(pkg, licensesDir);
    if (!texts.length) without.push(`${pkg.name} ${pkg.version} (${pkg.license ?? "no license named"}, ${pkg.repository ?? "no repository"})`);
    for (const text of new Set(texts)) usedBy.set(text, [...(usedBy.get(text) ?? []), `${pkg.name} ${pkg.version}`]);
  }
  if (without.length) {
    throw new Error(
      `These packages bring no license text:\n  ${without.join("\n  ")}\n` +
        "Put the text from the package's repository into bionodulo/licenses/rust/, with a line in the README of " +
        "bionodulo/licenses/, and name it in ADDED_TEXTS."
    );
  }
  const rows = sorted.map((pkg) => {
    // The addresses of the authors do not belong into the list.
    const authors = (pkg.authors ?? []).map((author) => author.replace(/\s*<[^>]*>/, "").trim()).filter(Boolean);
    const source = `https://crates.io/crates/${pkg.name}/${pkg.version}`;
    return `| ${[pkg.name, pkg.version, pkg.license ?? "see the text", authors.join(", "), source].map(cell).join(" | ")} |`;
  });
  const sections = [...usedBy].map(([text, users]) => `### ${users.join(", ")}\n\n\`\`\`\`\`text\n${text}\n\`\`\`\`\``);
  return [
    "# Rust packages in the BioNodulo desktop program",
    "Made by `desktop/scripts/prepare-licenses.mjs` when the installer was built. The list covers Windows, Linux and macOS, so " +
      "it also names packages that only another system uses. The packages are unmodified; the source code of each is at the address in the table.",
    ["## Packages", "", "| Package | Version | License | Authors | Source |", "| --- | --- | --- | --- | --- |", ...rows].join("\n"),
    "## License texts and copyright lines",
    ...sections,
    "",
  ].join("\n\n").trimEnd() + "\n";
}

function cargoMetadata(target) {
  const args = ["metadata", "--format-version", "1", "--locked", "--filter-platform", target];
  args.push("--manifest-path", path.join(desktop, "src-tauri", "Cargo.toml"));
  const { status, stdout, error } = spawnSync("cargo", args, {
    encoding: "utf8",
    maxBuffer: 2 ** 28,
    stdio: ["ignore", "pipe", "inherit"],
  });
  if (error) throw error;
  if (status !== 0) throw new Error(`cargo metadata exited ${status}`);
  return JSON.parse(stdout);
}

function main() {
  const licensesDir = path.resolve(desktop, "..", "bionodulo", "licenses");
  const stage = path.join(desktop, "assets", "bionodulo-backend", "bionodulo", "licenses");
  const checkOnly = process.argv.includes("--check");
  if (!checkOnly && !existsSync(stage)) throw new Error(`${stage} is missing: run prepare-backend.mjs first`);
  const packages = new Map();
  for (const target of TARGETS) {
    for (const pkg of shippedPackages(cargoMetadata(target))) packages.set(pkg.id, pkg);
  }
  const list = licenseList(packages.values(), licensesDir);
  if (!checkOnly) writeFileSync(path.join(stage, "rust.md"), list);
  console.log(`[prepare-licenses] ${packages.size} Rust packages, ${checkOnly ? "each with a text" : path.join(stage, "rust.md")}`);
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  try {
    main();
  } catch (error) {
    console.error("[prepare-licenses] FAILED:", error.message);
    process.exitCode = 1;
  }
}
