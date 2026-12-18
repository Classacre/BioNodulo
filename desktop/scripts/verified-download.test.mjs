import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { existsSync } from "node:fs";
import { mkdtemp, readFile, readdir, rm } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

import { downloadVerified, pinnedSha256 } from "./verified-download.mjs";

const here = path.dirname(fileURLToPath(import.meta.url));
const BODY = Buffer.from("a stand-in for a tool archive ".repeat(4096));
const SHA256 = createHash("sha256").update(BODY).digest("hex");
const quiet = { log: () => {} };

async function scratch(t) {
  const dir = await mkdtemp(path.join(os.tmpdir(), "bn-verified-download-"));
  t.after(() => rm(dir, { recursive: true, force: true }));
  return dir;
}

/** A fetch that answers every request with `body`, and counts the requests. */
function serving(body, init = {}) {
  const requests = [];
  const fetchImpl = async (url, options) => {
    requests.push({ url, options });
    return new Response(body, init);
  };
  return { fetchImpl, requests };
}

test("a download is kept under its name once its checksum matched", async (t) => {
  const dir = await scratch(t);
  const dest = path.join(dir, "nested", "tool.zip");
  const { fetchImpl, requests } = serving(BODY);

  await downloadVerified("https://example.org/tool.zip", dest, SHA256, { fetchImpl, ...quiet });

  assert.deepEqual(await readFile(dest), BODY);
  assert.deepEqual(await readdir(path.dirname(dest)), ["tool.zip"], "no partial file is left");
  assert.equal(requests.length, 1);
  assert.equal(requests[0].options.redirect, "follow");
});

test("a checksum mismatch fails and leaves nothing behind", async (t) => {
  const dir = await scratch(t);
  const dest = path.join(dir, "tool.zip");
  const { fetchImpl } = serving(Buffer.from("something else than what was pinned"));

  await assert.rejects(
    downloadVerified("https://example.org/tool.zip", dest, SHA256, { fetchImpl, ...quiet }),
    (error) => {
      assert.match(error.message, /checksum mismatch for https:\/\/example\.org\/tool\.zip/);
      assert.match(error.message, new RegExp(`expected sha256 ${SHA256}`));
      return true;
    }
  );
  assert.deepEqual(await readdir(dir), []);
});

test("an asset without a recorded checksum is not even requested", async (t) => {
  const dir = await scratch(t);
  const { fetchImpl, requests } = serving(BODY);
  for (const missing of [undefined, "", "abc", SHA256.toUpperCase()]) {
    await assert.rejects(
      downloadVerified("https://example.org/tool.zip", path.join(dir, "tool.zip"), missing, { fetchImpl, ...quiet }),
      /no sha256 given/
    );
  }
  assert.equal(requests.length, 0);
  assert.deepEqual(await readdir(dir), []);
});

test("a failed request is reported with its status", async (t) => {
  const dir = await scratch(t);
  const { fetchImpl } = serving("Not Found", { status: 404 });
  await assert.rejects(
    downloadVerified("https://example.org/tool.zip", path.join(dir, "tool.zip"), SHA256, { fetchImpl, ...quiet }),
    /download failed 404/
  );
  assert.ok(!existsSync(path.join(dir, "tool.zip")));
});

test("a transfer that breaks off leaves no partial file", async (t) => {
  const dir = await scratch(t);
  const body = new ReadableStream({
    start(controller) {
      controller.enqueue(BODY.subarray(0, 1000));
      controller.error(new Error("connection reset"));
    },
  });
  const fetchImpl = async () => new Response(body);
  await assert.rejects(
    downloadVerified("https://example.org/tool.zip", path.join(dir, "tool.zip"), SHA256, { fetchImpl, ...quiet }),
    /connection reset/
  );
  assert.deepEqual(await readdir(dir), []);
});

test("the checksum of an asset comes from the table of its release", () => {
  const table = { "1.2.3": { "tool-x64.zip": SHA256 } };
  assert.equal(pinnedSha256(table, "1.2.3", "tool-x64.zip"), SHA256);
  // Another architecture, or a version override without its checksums.
  assert.throws(() => pinnedSha256(table, "1.2.3", "tool-arm64.zip"), /no sha256 recorded for tool-arm64\.zip of release 1\.2\.3/);
  assert.throws(() => pinnedSha256(table, "9.9.9", "tool-x64.zip"), /no sha256 recorded/);
  assert.throws(() => pinnedSha256({ "1.2.3": { "tool-x64.zip": "not-a-hash" } }, "1.2.3", "tool-x64.zip"), /no sha256 recorded/);
});

test("both fetch scripts download only through the verified path", async () => {
  for (const script of ["prepare-python.mjs", "prepare-cloudflared.mjs"]) {
    const source = await readFile(path.join(here, script), "utf8");
    assert.match(source, /from "\.\/verified-download\.mjs"/, script);
    assert.doesNotMatch(source, /\bfetch\(/, `${script} fetches on its own`);
    assert.doesNotMatch(source, /createWriteStream/, `${script} writes a download on its own`);
  }
});
