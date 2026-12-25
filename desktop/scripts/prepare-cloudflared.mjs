// Fetch the cloudflared binary for the current OS into assets/cloudflared/<os>/,
// mirroring the uv fetch in prepare-python.mjs.
//
//   assets/cloudflared/<os>/cloudflared[.exe]
//
// Run once per build machine before tauri build. Idempotent.
import { mkdir, rm, chmod, copyFile } from "node:fs/promises";
import { existsSync } from "node:fs";
import { spawn } from "node:child_process";
import path from "node:path";
import os from "node:os";
import { fileURLToPath } from "node:url";
import { downloadVerified, pinnedSha256 } from "./verified-download.mjs";
import { tarCommand } from "./tar-command.mjs";

const here = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(here, "..");

// macOS stays behind because the app promises macOS 12. cloudflared 2026.10.0
// for macOS is built with Go 1.27, whose programs need macOS 13, and names
// macOS 15 as its minimum. Read both from the binary itself before moving on:
// the Go version in cloudflared's build files is not the one the macOS
// binaries are built with.
const CLOUDFLARED_VERSION =
  process.env.BIONODULO_CLOUDFLARED_VERSION || (process.platform === "darwin" ? "2024.12.2" : "2026.12.2");

// SHA-256 of every file this script may fetch, by release and file name, one
// per operating system and architecture that has a published build. The
// binary ends up inside the installer, so a file that does not match fails
// the build. A version override needs its checksums added here first.
//
// The Windows and Linux values are those of the "SHA256 Checksums" list in
// the release notes. For the two macOS archives that list gives the checksum
// of the `cloudflared` binary inside, not of the `.tgz` that is downloaded,
// so the values here are of the archives themselves; when they were recorded,
// the binary in each had the checksum the release notes give (amd64
// a990c257...5a6c, arm64 dd7504a9...5cdc). Check the same way when updating:
//   curl -sL <url> | sha256sum
//   curl -sL <url> | tar -xzOf - cloudflared | sha256sum
const CLOUDFLARED_SHA256 = {
  "2024.12.2": {
    "cloudflared-darwin-amd64.tgz": "71b17468bab0426b20959d4eeadfff3658d07c636beea472539e0781381559cc",
    "cloudflared-darwin-arm64.tgz": "30eb982ab6dda1e12dbc17b3a9d51c80362874544032930055354965b1930621",
  },
  "2026.12.2": {
    "cloudflared-windows-amd64.exe": "6957105acaf646bd45a85f651057bde93738a7124dc41d6324f8abfe530a7264",
    "cloudflared-linux-amd64": "758796d8fdea3c095a6899865e50a7a80b99d12d63a6e0e881ac14dcb1da51c2",
    "cloudflared-linux-arm64": "4dcab96c353485a9b7f3919c2762f2875560553469460c821a696b6f16e2d947",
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

function cloudflaredAsset() {
  const a = arch();
  switch (process.platform) {
    case "win32":
      return {
        url: a === "arm64" ? "cloudflared-windows-arm64.exe" : "cloudflared-windows-amd64.exe",
        bin: "cloudflared.exe",
        extract: false,
      };
    case "darwin":
      return {
        url: a === "arm64" ? "cloudflared-darwin-arm64.tgz" : "cloudflared-darwin-amd64.tgz",
        bin: "cloudflared",
        extract: true,
      };
    default:
      return {
        url: a === "arm64" ? "cloudflared-linux-arm64" : "cloudflared-linux-amd64",
        bin: "cloudflared",
        extract: false,
      };
  }
}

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
    // Not the bare name: on a Git Bash PATH that is Git's GNU tar, which
    // reads the drive letter of an archive path as a remote computer.
    await runCmd(...tarCommand({ archivePath, destDir }));
  }
}

async function findFile(dir, name) {
  const { readdir } = await import("node:fs/promises");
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

async function prepareCloudflared() {
  const { url, bin, extract: needsExtract } = cloudflaredAsset();
  const destDir = path.join(root, "assets", "cloudflared", osKey());
  const destBin = path.join(destDir, bin);

  if (existsSync(destBin)) {
    console.log(`[prepare-cloudflared] cloudflared already present for ${osKey()}`);
    return;
  }

  const releaseUrl = `https://github.com/cloudflare/cloudflared/releases/download/${CLOUDFLARED_VERSION}/${url}`;
  const tmp = path.join(os.tmpdir(), `cloudflared-${Date.now()}-${url}`);
  await downloadVerified(releaseUrl, tmp, pinnedSha256(CLOUDFLARED_SHA256, CLOUDFLARED_VERSION, url), {
    log: (message) => console.log(`[prepare-cloudflared] ${message}`),
  });

  await mkdir(destDir, { recursive: true });

  if (needsExtract) {
    const extractDir = path.join(os.tmpdir(), `cloudflared-extract-${Date.now()}`);
    await extract(tmp, extractDir);
    const found = await findFile(extractDir, bin);
    if (!found) throw new Error(`cloudflared binary not found after extracting ${url}`);
    await copyFile(found, destBin);
    await rm(extractDir, { recursive: true, force: true });
  } else {
    await copyFile(tmp, destBin);
  }

  if (process.platform !== "win32") await chmod(destBin, 0o755);
  await rm(tmp, { force: true });
  console.log(`[prepare-cloudflared] staged cloudflared -> ${destBin}`);
}

try {
  await prepareCloudflared();
  console.log("[prepare-cloudflared] done.");
} catch (err) {
  console.error("[prepare-cloudflared] FAILED:", err.message);
  console.error(
    "  cloudflared is required for collab tunnels. In CI ensure network access to GitHub releases."
  );
  process.exit(1);
}
