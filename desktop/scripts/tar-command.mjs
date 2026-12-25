// Which tar unpacks a downloaded archive, and with which arguments.
//
// On Windows the first tar on a Git Bash PATH is Git's own GNU tar, which reads
// the archive path "C:\..." as "the host C, the path \...", so preparing the
// build from Git Bash stops with "Cannot connect to C: resolve failed". The
// bsdtar that ships with Windows reads a drive letter, so it is called by its
// full path, not by the bare name that a PATH decides.

/**
 * The program and arguments that unpack a .tar.gz archive into a folder.
 *
 * @param {{platform?: string, archivePath: string, destDir: string, env?: Record<string, string | undefined>}} options
 * @returns {[command: string, args: string[]]}
 */
export function tarCommand({ platform = process.platform, archivePath, destDir, env = process.env }) {
  const args = ["-xzf", archivePath, "-C", destDir];
  if (platform !== "win32") return ["tar", args];
  const systemRoot = env.SystemRoot || env.SYSTEMROOT || "C:\\Windows";
  return [`${systemRoot}\\System32\\tar.exe`, args];
}
