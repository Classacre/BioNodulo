// Fetch the embedded/standalone Python distribution and the `uv` binary for the
// current OS into assets/, mirroring ComfyUI Desktop's bundled-tools layout:
//
//   assets/uv/<os>/uv[.exe]
//   assets/python-embedded/<os>/...   (python-build-standalone, or win-embeddable)
//
// Heavy Python *dependencies* are NOT bundled — they're installed at first run
// into a per-user venv via uv (keeps the installer ~thin, ComfyUI pattern).
//
// Run this once per build machine before `tauri build`. Idempotent.
import { mkdir, rm, chmod, copyFile, readdir } from "node:fs/promises";
import { existsSync } from "node:fs";
import { spawn } from "node:child_process";
import path from "node:path";
import os from "node:os";
import { fileURLToPath } from "node:url";
import { downloadVerified, pinnedSha256 } from "./verified-download.mjs";

const here = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(here, "..");

const PY_VERSION = process.env.BIONODULO_PY_VERSION || "3.12.8";
const UV_VERSION = process.env.BIONODULO_UV_VERSION || "0.5.11";
// python-build-standalone release tag matching the Python version above.
const PBS_TAG = process.env.BIONODULO_PBS_TAG || "20241219";

// SHA-256 of every archive this script may fetch, by release and file name,
// one per operating system and architecture that has a published build. Both
// tools end up inside the installer, so a file that does not match fails the
// build. A version override needs its checksums added here first.
//
// uv publishes `<asset>.sha256` next to each asset of a release.
const UV_SHA256 = {
  "0.5.11": {
    "uv-x86_64-pc-windows-msvc.zip": "3e8203e6434b45427f20824419f8d8d53f970a76d94ccdcad07f8498fa01a9d0",
    "uv-x86_64-apple-darwin.tar.gz": "7e23d1d892c23f9e74245c4fd3d3e246438ce9b34460f85eee61f784de137b0b",
    "uv-aarch64-apple-darwin.tar.gz": "695f3640d5b1a4e28de7e36e3a2e14072852dcc6c70bf9e4deec6ada00d516b4",
    "uv-x86_64-unknown-linux-gnu.tar.gz": "14411de26cdea5f5139fafaf2b675b1c633e744dd49c6d6a9fc8817ec065158b",
    "uv-aarch64-unknown-linux-gnu.tar.gz": "055c329c38a93c01d378349d51cb4d521d1998c8a79355ddc00f863ce451942f",
  },
};
// python-build-standalone publishes one `SHA256SUMS` file per release.
const PBS_SHA256 = {
  "20241219": {
    "cpython-3.12.8+20241219-x86_64-pc-windows-msvc-install_only.tar.gz":
      "de7e417d1abc46f187790a06a1a691532793f509e0b7f8be79cec25c5fb5f108",
    "cpython-3.12.8+20241219-x86_64-apple-darwin-install_only.tar.gz":
      "ab7a99c78c8afaf74e4ee2d2c696bb47b08ac76836608279729665a9162feb46",
    "cpython-3.12.8+20241219-aarch64-apple-darwin-install_only.tar.gz":
      "f6a470078ddebdecfc94c8de65d4cab8ac06ef0d78e5388d3499463c0dccca93",
    "cpython-3.12.8+20241219-x86_64-unknown-linux-gnu-install_only.tar.gz":
      "e172c063cdad4ab016f78834b1ef9fedfac80aae08918188fe6ebb3b325ce347",
    "cpython-3.12.8+20241219-aarch64-unknown-linux-gnu-install_only.tar.gz":
      "a62471474659e7aed1f96a5526d535f5b04fe0db631992974b5c10ee7c0e2999",
  },
};

function osKey() {
  if (process.platform === "win32") return "windows";
  if (process.platform === "darwin") return "macos";
  return "linux";
}

function arch() {
  return process.arch === "arm64" ? "arm64" : "x64";
}

// --- uv ---------------------------------------------------------------------
function uvAsset() {
  const a = arch();
  switch (process.platform) {
    case "win32":
      return { url: `uv-${a === "arm64" ? "aarch64" : "x86_64"}-pc-windows-msvc.zip`, bin: "uv.exe" };
    case "darwin":
      return { url: `uv-${a === "arm64" ? "aarch64" : "x86_64"}-apple-darwin.tar.gz`, bin: "uv" };
    default:
      return { url: `uv-${a === "arm64" ? "aarch64" : "x86_64"}-unknown-linux-gnu.tar.gz`, bin: "uv" };
  }
}

// --- python-build-standalone -------------------------------------------------
function pythonAsset() {
  const a = arch();
  const base = `cpython-${PY_VERSION}+${PBS_TAG}`;
  switch (process.platform) {
    case "win32":
      return `${base}-${a === "arm64" ? "aarch64" : "x86_64"}-pc-windows-msvc-install_only.tar.gz`;
    case "darwin":
      return `${base}-${a === "arm64" ? "aarch64" : "x86_64"}-apple-darwin-install_only.tar.gz`;
    default:
      return `${base}-${a === "arm64" ? "aarch64" : "x86_64"}-unknown-linux-gnu-install_only.tar.gz`;
  }
}

const log = (message) => console.log(`[prepare-python] ${message}`);

function runCmd(cmd, args, cwd) {
  return new Promise((resolve, reject) => {
    const child = spawn(cmd, args, { cwd, stdio: "inherit" });
    child.on("error", reject);
    child.on("exit", (code) => (code === 0 ? resolve() : reject(new Error(`${cmd} exited ${code}`))));
  });
}

async function extract(archivePath, destDir) {
  await mkdir(destDir, { recursive: true });
  if (archivePath.endsWith(".zip")) {
    if (process.platform === "win32") {
      await runCmd("powershell", [
        "-NoProfile",
        "-Command",
        `Expand-Archive -Force -LiteralPath '${archivePath}' -DestinationPath '${destDir}'`,
      ]);
    } else {
      await runCmd("unzip", ["-o", archivePath, "-d", destDir]);
    }
  } else {
    await runCmd("tar", ["-xzf", archivePath, "-C", destDir]);
  }
}

async function prepareUv() {
  const { url, bin } = uvAsset();
  const destDir = path.join(root, "assets", "uv", osKey());
  if (existsSync(path.join(destDir, bin))) {
    console.log(`[prepare-python] uv already present for ${osKey()}`);
    return;
  }
  const tmp = path.join(os.tmpdir(), `uv-${Date.now()}-${url}`);
  await downloadVerified(
    `https://github.com/astral-sh/uv/releases/download/${UV_VERSION}/${url}`,
    tmp,
    pinnedSha256(UV_SHA256, UV_VERSION, url),
    { log }
  );
  const extractDir = path.join(os.tmpdir(), `uv-extract-${Date.now()}`);
  await extract(tmp, extractDir);

  // Archives may nest the binary one directory deep; find it.
  const found = await findFile(extractDir, bin);
  if (!found) throw new Error(`uv binary not found after extracting ${url}`);
  await mkdir(destDir, { recursive: true });
  // copyFile (not rename): on Windows runners tmp is on C: and the workspace on
  // D:, so a cross-device rename throws EXDEV.
  await copyFile(found, path.join(destDir, bin));
  if (process.platform !== "win32") await chmod(path.join(destDir, bin), 0o755);
  await rm(tmp, { force: true });
  await rm(extractDir, { recursive: true, force: true });
  console.log(`[prepare-python] staged uv -> ${path.join(destDir, bin)}`);
}

async function preparePython() {
  const asset = pythonAsset();
  const destDir = path.join(root, "assets", "python-embedded", osKey());
  if (existsSync(destDir) && (await readdir(destDir).catch(() => [])).length > 0) {
    console.log(`[prepare-python] python-embedded already present for ${osKey()}`);
    return;
  }
  const tmp = path.join(os.tmpdir(), `py-${Date.now()}.tar.gz`);
  await downloadVerified(
    `https://github.com/astral-sh/python-build-standalone/releases/download/${PBS_TAG}/${asset}`,
    tmp,
    pinnedSha256(PBS_SHA256, PBS_TAG, asset),
    { log }
  );
  await mkdir(destDir, { recursive: true });
  // install_only archives extract a top-level `python/` dir; flatten it.
  const extractDir = path.join(os.tmpdir(), `py-extract-${Date.now()}`);
  await extract(tmp, extractDir);
  const inner = path.join(extractDir, "python");
  await cpDir(existsSync(inner) ? inner : extractDir, destDir);
  await rm(tmp, { force: true });
  await rm(extractDir, { recursive: true, force: true });
  await pruneUnused(destDir);
  await slimNativeLibs(destDir);
  console.log(`[prepare-python] staged python-embedded -> ${destDir}`);
}

// The install_only distribution ships an UNSTRIPPED libpython (~200MB), and our
// dereferencing copy (cpDir) duplicates the bare linker stub (libpython3.12.so ==
// libpython3.12.so.1.0). Runtime needs only the versioned soname, stripped.
// Unix-only + best-effort: failures never abort the build. (~470MB -> ~75MB.)
async function slimNativeLibs(destDir) {
  if (process.platform === "win32") return; // Windows uses pythonNNN.dll, no bloat
  // 1. Drop bare linker stubs duplicated by dereferencing (keep versioned soname).
  const libDir = path.join(destDir, "lib");
  try {
    for (const name of await readdir(libDir)) {
      if (/^libpython[0-9.]+\.so$/.test(name) && existsSync(path.join(libDir, `${name}.1.0`))) {
        await rm(path.join(libDir, name), { force: true });
      }
    }
  } catch {
    /* lib/ layout differs; skip */
  }
  // 2. Strip debug symbols from every native shared object.
  const stripFlag = process.platform === "darwin" ? "-S" : "--strip-debug";
  const nativeLibs = await findFilesBy(destDir, (n) => /\.(so|dylib)(\.[0-9.]+)?$/.test(n));
  for (const lib of nativeLibs) {
    try {
      await runCmd("strip", [stripFlag, lib]);
    } catch {
      /* not strippable / strip unavailable — best effort */
    }
  }
}

async function findFilesBy(dir, pred) {
  const out = [];
  const entries = await readdir(dir, { withFileTypes: true });
  for (const e of entries) {
    const full = path.join(dir, e.name);
    if (e.isDirectory()) {
      out.push(...(await findFilesBy(full, pred)));
    } else if (e.isFile() && pred(e.name)) {
      out.push(full);
    }
  }
  return out;
}

// Subtrees the headless FastAPI backend never needs: GUI toolkits (Tk/Tcl/Tix —
// there is no libtk runtime and no DISPLAY, so tkinter cannot function anyway),
// the curses terminfo DB, dev/legacy tooling (idle, 2to3, lib2to3, turtledemo),
// help() data, and ensurepip (uv `--seed` provides pip from its own wheels).
// Best-effort: paths absent on a given OS layout are skipped (rm force). Covers
// both the linux/macos (`lib/`, lowercase) and Windows (`Lib/`, `tcl/`) layouts.
const PRUNE_UNUSED = [
  // linux / macos layout
  "lib/python3.12/turtledemo",
  "lib/python3.12/idlelib",
  "lib/python3.12/lib2to3",
  "lib/python3.12/tkinter",
  "lib/python3.12/ensurepip",
  "lib/python3.12/pydoc_data",
  "lib/tcl8.6",
  "lib/tcl8",
  "lib/tk8.6",
  "lib/Tix8.4.3",
  "lib/itcl4.2.2",
  "lib/thread2.8.7",
  "share/man",
  "share/terminfo",
  "bin/idle3",
  "bin/idle3.12",
  "bin/2to3",
  "bin/2to3-3.12",
  // Windows layout
  "Lib/turtledemo",
  "Lib/idlelib",
  "Lib/lib2to3",
  "Lib/tkinter",
  "Lib/ensurepip",
  "Lib/pydoc_data",
  "tcl",
];

async function pruneUnused(destDir) {
  for (const rel of PRUNE_UNUSED) {
    await rm(path.join(destDir, rel), { recursive: true, force: true });
  }
}

async function cpDir(src, dest) {
  const { cp } = await import("node:fs/promises");
  // `dereference: true` is REQUIRED. python-build-standalone ships ~1000
  // symlinks (python3 -> python3.12, libpython, pkgconfig, terminfo). Node's
  // fs.cp default rewrites each symlink to its RESOLVED ABSOLUTE path, which
  // points into the temp extraction dir and dangles once that dir is removed —
  // and Tauri's resource bundler refuses to bundle a path that "doesn't exist".
  // Dereferencing copies real file content, producing a symlink-free tree.
  await cp(src, dest, { recursive: true, dereference: true });
}

async function findFile(dir, name) {
  const entries = await readdir(dir, { withFileTypes: true });
  for (const e of entries) {
    const full = path.join(dir, e.name);
    if (e.isDirectory()) {
      const found = await findFile(full, name);
      if (found) return found;
    } else if (e.name === name) {
      return full;
    }
  }
  return null;
}

try {
  await prepareUv();
  await preparePython();
  console.log("[prepare-python] done.");
} catch (err) {
  console.error("[prepare-python] FAILED:", err.message);
  console.error(
    "  These assets are required for packaging. In CI ensure network access to GitHub releases."
  );
  process.exit(1);
}
