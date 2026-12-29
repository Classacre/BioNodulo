// Download a pinned build input to disk and keep it only when its SHA-256 is
// the one recorded for it. The interpreter, uv and cloudflared fetched at
// build time are shipped inside the installer, so a file that differs from
// what was pinned must fail the build, not reach users.
import { createHash } from "node:crypto";
import { createWriteStream } from "node:fs";
import { mkdir, rename, rm } from "node:fs/promises";
import path from "node:path";
import { Readable, Transform } from "node:stream";
import { pipeline } from "node:stream/promises";

/**
 * The checksum recorded for `asset` in `table[release]`. An asset without one
 * is refused: a version override has to bring its checksums with it.
 */
export function pinnedSha256(table, release, asset) {
  const sha256 = table[release]?.[asset];
  if (!/^[0-9a-f]{64}$/.test(sha256 ?? "")) {
    throw new Error(
      `no sha256 recorded for ${asset} of release ${release}; ` +
        "add it to the table in this script from the release's published checksums"
    );
  }
  return sha256;
}

/**
 * Fetch `url` to `dest`. The body is streamed to `<dest>.partial` while it is
 * hashed and renamed only after the hash matched, so `dest` never holds an
 * unverified file; a mismatch or a broken transfer leaves nothing behind.
 */
export async function downloadVerified(url, dest, sha256, { fetchImpl = fetch, log = console.log } = {}) {
  if (!/^[0-9a-f]{64}$/.test(sha256 ?? "")) throw new Error(`no sha256 given for ${url}`);
  log(`downloading ${url}`);
  const res = await fetchImpl(url, { redirect: "follow" });
  if (!res.ok || !res.body) throw new Error(`download failed ${res.status} for ${url}`);
  await mkdir(path.dirname(dest), { recursive: true });
  const partial = `${dest}.partial`;
  const hash = createHash("sha256");
  const hashing = new Transform({
    transform(chunk, _encoding, done) {
      hash.update(chunk);
      done(null, chunk);
    },
  });
  try {
    await pipeline(Readable.fromWeb(res.body), hashing, createWriteStream(partial));
    const got = hash.digest("hex");
    if (got !== sha256) {
      throw new Error(`checksum mismatch for ${url}: expected sha256 ${sha256}, got ${got}`);
    }
    await rename(partial, dest);
  } catch (error) {
    await rm(partial, { force: true });
    throw error;
  }
}
