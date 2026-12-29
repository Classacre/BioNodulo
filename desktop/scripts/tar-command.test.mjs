// Preparing the build from Git Bash on Windows used to stop at the first
// archive, because Git's GNU tar reads "C:\..." as the name of a remote
// computer. The command must name the tar of Windows itself by its full path.
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import test from "node:test";

import { tarCommand } from "./tar-command.mjs";

const ARCHIVE = "C:\\Users\\dev\\BioNodulo\\desktop\\assets\\python.tar.gz";
const DEST = "C:\\Users\\dev\\BioNodulo\\desktop\\assets\\python";

test("on Windows it is the tar of the system, by its full path", () => {
  const [command, args] = tarCommand({
    platform: "win32",
    archivePath: ARCHIVE,
    destDir: DEST,
    env: { SystemRoot: "C:\\Windows" },
  });

  assert.equal(command, "C:\\Windows\\System32\\tar.exe");
  assert.deepEqual(args, ["-xzf", ARCHIVE, "-C", DEST]);
});

test("a system folder of its own is honoured", () => {
  const [command] = tarCommand({
    platform: "win32",
    archivePath: ARCHIVE,
    destDir: DEST,
    env: { SystemRoot: "D:\\Windows" },
  });

  assert.equal(command, "D:\\Windows\\System32\\tar.exe");
});

test("without SystemRoot it is the usual place, never the bare name", () => {
  const [command] = tarCommand({ platform: "win32", archivePath: ARCHIVE, destDir: DEST, env: {} });

  assert.equal(command, "C:\\Windows\\System32\\tar.exe");
  assert.notEqual(command, "tar");
});

for (const platform of ["darwin", "linux"]) {
  test(`on ${platform} the command is unchanged`, () => {
    assert.deepEqual(
      tarCommand({ platform, archivePath: "/tmp/python.tar.gz", destDir: "/tmp/python", env: {} }),
      ["tar", ["-xzf", "/tmp/python.tar.gz", "-C", "/tmp/python"]],
    );
  });
}

test("on Windows a .zip goes to the same tar, not to PowerShell", () => {
  const zip = "C:\\Users\\dev\\BioNodulo\\desktop\\assets\\uv.zip";
  assert.deepEqual(
    tarCommand({ platform: "win32", archivePath: zip, destDir: DEST, env: { SystemRoot: "C:\\Windows" } }),
    ["C:\\Windows\\System32\\tar.exe", ["-xf", zip, "-C", DEST]],
  );
});

test("elsewhere a .zip goes to unzip", () => {
  assert.deepEqual(tarCommand({ platform: "linux", archivePath: "/tmp/uv.zip", destDir: "/tmp/uv", env: {} }), [
    "unzip",
    ["-o", "/tmp/uv.zip", "-d", "/tmp/uv"],
  ]);
});

test("the tar of Windows really unpacks a .zip, over an older copy too", { skip: process.platform !== "win32" }, () => {
  const folder = mkdtempSync(path.join(tmpdir(), "bn-unzip-"));
  try {
    const source = path.join(folder, "source");
    const destDir = path.join(folder, "with a space");
    mkdirSync(source);
    mkdirSync(destDir);
    writeFileSync(path.join(source, "uv.exe"), "new");
    writeFileSync(path.join(destDir, "uv.exe"), "old");
    const archivePath = path.join(folder, "uv.zip");
    const [tar] = tarCommand({ archivePath, destDir });
    assert.equal(spawnSync(tar, ["--format", "zip", "-cf", archivePath, "-C", source, "uv.exe"]).status, 0);
    assert.equal(readFileSync(archivePath).toString("latin1", 0, 2), "PK");

    const [command, args] = tarCommand({ archivePath, destDir });
    const done = spawnSync(command, args, { encoding: "utf8" });

    assert.equal(done.status, 0, done.stderr);
    assert.equal(readFileSync(path.join(destDir, "uv.exe"), "utf8"), "new");
  } finally {
    rmSync(folder, { recursive: true, force: true });
  }
});
