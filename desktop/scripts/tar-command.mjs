// Which tar unpacks a downloaded archive, and with which arguments.
//
// On Windows the first tar on a Git Bash PATH is Git's own GNU tar, which reads
// the archive path "C:\..." as "the host C, the path \...", so preparing the
// build from Git Bash stops with "Cannot connect to C: resolve failed". The
// bsdtar that ships with Windows reads a drive letter, so it is called by its
// full path, not by the bare name that a PATH decides.
//
// That bsdtar also reads .zip, so Windows needs no PowerShell for one. Windows
// PowerShell started below PowerShell 7 (the shell of a GitHub job) finds the
// newer shell's Archive module first, and Expand-Archive then stops with
// "Cannot find an overload for ExtractToDirectory".

/**
 * The program and arguments that unpack a .tar.gz or .zip archive into a folder.
 *
 * @param {{platform?: string, archivePath: string, destDir: string, env?: Record<string, string | undefined>}} options
 * @returns {[command: string, args: string[]]}
 */
export function tarCommand({ platform = process.platform, archivePath, destDir, env = process.env }) {
  const zip = archivePath.endsWith(".zip");
  if (platform !== "win32") {
    return zip ? ["unzip", ["-o", archivePath, "-d", destDir]] : ["tar", ["-xzf", archivePath, "-C", destDir]];
  }
  const args = [zip ? "-xf" : "-xzf", archivePath, "-C", destDir];
  const systemRoot = env.SystemRoot || env.SYSTEMROOT || "C:\\Windows";
  return [`${systemRoot}\\System32\\tar.exe`, args];
}
