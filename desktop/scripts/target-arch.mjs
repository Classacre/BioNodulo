/**
 * The processor the installer is built for.
 *
 * Both macOS installers are built on an Apple silicon machine, so the
 * processor of the build machine says nothing about the one for Intel: until
 * 0.1.1-alpha.10 that installer carried the arm64 Python, uv and cloudflared,
 * and setup stopped on every Intel Mac at its first step.
 */
import { open } from 'node:fs/promises';

const NAMES = { arm64: 'arm64', aarch64: 'arm64', x64: 'x64', x86_64: 'x64' };

/** `arm64` or `x64`: what BIONODULO_TARGET_ARCH says, else the processor of this machine. */
export function targetArch(env = process.env, own = process.arch) {
  const asked = env.BIONODULO_TARGET_ARCH;
  if (!asked) return own === 'arm64' ? 'arm64' : 'x64';
  if (!NAMES[asked]) throw new Error(`BIONODULO_TARGET_ARCH is "${asked}"; it is one of ${Object.keys(NAMES).join(', ')}.`);
  return NAMES[asked];
}

// The first eight bytes of a 64-bit Mach-O program: the magic number and the
// processor, both little-endian.
const MACH_O_64 = 0xfeedfacf;
const PROCESSORS = { 0x01000007: 'x64', 0x0100000c: 'arm64' };

/** The processor a macOS program is for; null when the file is no single-processor Mach-O program. */
export async function machOArch(file) {
  const handle = await open(file);
  try {
    const { bytesRead, buffer } = await handle.read(Buffer.alloc(8), 0, 8, 0);
    if (bytesRead < 8 || buffer.readUInt32LE(0) !== MACH_O_64) return null;
    return PROCESSORS[buffer.readUInt32LE(4)] ?? null;
  } finally {
    await handle.close();
  }
}

/** Fails the build when a staged macOS program is for another processor than the installer. */
export async function assertTargetArch(file, { platform = process.platform, wanted = targetArch() } = {}) {
  if (platform !== 'darwin') return;
  const found = await machOArch(file);
  if (found !== wanted) {
    throw new Error(`${file} is a program for ${found ?? 'an unknown processor'}, and the installer is for ${wanted}. Delete desktop/assets and stage again.`);
  }
}
