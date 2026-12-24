// Preparing the build from Git Bash on Windows used to stop at the first
// archive, because Git's GNU tar reads "C:\..." as the name of a remote
// computer. The command must name the tar of Windows itself by its full path.
import assert from "node:assert/strict";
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
