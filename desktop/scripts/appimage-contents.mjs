/**
 * List the system libraries that the Linux AppImage carries away from the
 * build machine, beside the LICENSE of the staged backend:
 *   node appimage-contents.mjs [--listing <file>] [--appdir <folder>] [--out <folder>]
 *
 * The AppImage is one file that runs on other distributions, so the bundler
 * copies GTK, WebKitGTK, their dependencies and the loaders they open into the
 * AppDir. Most of them are under the LGPL, which asks that whoever gets the
 * program is told what it holds and where that code comes from. Nothing else in
 * the build writes that down: the Rust list of prepare-licenses.mjs covers the
 * program's own packages, not the libraries of the machine it was built on.
 *
 * Every library is traced back to the Debian package it came from, and that
 * package's version, licence and copyright text travel with the list. A library
 * that belongs to no package, or to one that brings no copyright text, stops
 * the build: it would be shipped with nothing said about it.
 *
 * --listing reads the recorded library names of desktop/appimage-libraries.txt
 * instead of an AppDir, which is what the step before the bundle has, because
 * the AppDir is only built afterwards. The list written then is the one that
 * travels inside the AppImage, so --appdir, which reads the real AppDir of the
 * finished bundle, stops the build when it holds a library whose name is not
 * recorded.
 */
import { spawnSync } from "node:child_process";
import { existsSync, readdirSync, readFileSync, writeFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const desktop = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");

/** The recorded names, so the step before the bundle writes the same list the AppDir holds. */
export const RECORDED_LISTING = path.join(desktop, "appimage-libraries.txt");
/** Where the list goes: the staged backend, beside its LICENSE. */
export const STAGED_BACKEND = path.join(desktop, "assets", "bionodulo-backend");
export const LIST_NAME = "APPIMAGE_CONTENTS.md";

/**
 * Libraries of the AppDir that are not taken from the machine: the backend's own
 * tree carries the texts of Python and of the tools it installs, and the
 * program's own code is in the Rust list.
 */
const OURS = [/(^|\/)bionodulo-backend(\/|$)/, /(^|\/)python-embedded(\/|$)/];
const SHARED_OBJECT = /\.so(\.\d+)*$/;

/** The library files of an AppDir listing, as names without their folder, sorted and without repeats. */
export function libraryFiles(paths) {
  const names = paths
    .map((entry) => entry.replaceAll("\\", "/"))
    .filter((entry) => SHARED_OBJECT.test(entry) && !OURS.some((ours) => ours.test(entry)))
    .map((entry) => entry.slice(entry.lastIndexOf("/") + 1));
  return [...new Set(names)].sort();
}

/** Every file of a folder, as paths relative to it. */
export function filesUnder(folder) {
  return readdirSync(folder, { recursive: true, withFileTypes: true })
    .filter((entry) => entry.isFile() || entry.isSymbolicLink())
    .map((entry) => path.relative(folder, path.join(entry.parentPath, entry.name)));
}

/** The library names a listing records; its comment lines are no names. */
export function recordedLibraries(listing = RECORDED_LISTING) {
  const lines = readFileSync(listing, "utf8").split("\n").map((line) => line.trim());
  return libraryFiles(lines.filter((line) => !line.startsWith("#")));
}

/** The licences a Debian copyright text names, in the order they first appear. */
export function licensesOf(copyright) {
  const named = [...copyright.matchAll(/^License:[ \t]*(\S.*)$/gm)].map(([, value]) => value.trim());
  return [...new Set(named)];
}

/** The address of the code: what the copyright text names, else the package's home page. */
export function sourceOf(copyright, homepage, pkg) {
  const source = /^Source:[ \t]*(\S.*)$/m.exec(copyright)?.[1]?.trim();
  const address = /https?:\/\/\S+/.exec(source ?? "")?.[0] ?? (homepage || "").trim();
  return address || `https://packages.ubuntu.com/search?searchon=names&keywords=${pkg}`;
}

/**
 * What each library is, asked of the build machine. `ask` answers for a package
 * manager; the test hands in recorded answers instead of running dpkg.
 */
export function describeLibraries(files, ask, { strict = true } = {}) {
  const nameless = [];
  const textless = [];
  const libraries = [];
  for (const file of files) {
    const pkg = ask.owner(file);
    if (!pkg) {
      nameless.push(file);
      continue;
    }
    const copyright = ask.copyright(pkg);
    if (!copyright || !copyright.trim()) {
      textless.push(`${file} (${pkg})`);
      continue;
    }
    const { version, homepage } = ask.details(pkg);
    libraries.push({
      file,
      package: pkg,
      version: version || "unknown",
      licenses: licensesOf(copyright),
      source: sourceOf(copyright, homepage, pkg),
      copyright: copyright.replaceAll("\r\n", "\n").trim(),
    });
  }
  if (!strict && !textless.length) {
    // A recorded name that this machine does not have says nothing about what
    // the AppImage holds; only the AppDir of the finished bundle does.
    if (nameless.length) console.warn(`[appimage-contents] not on this machine: ${nameless.join(", ")}`);
    return libraries;
  }
  if (nameless.length || textless.length) {
    const lines = [];
    if (nameless.length) {
      lines.push(`These libraries of the AppImage belong to no package of the build machine:\n  ${nameless.join("\n  ")}`);
    }
    if (textless.length) {
      lines.push(`These packages bring no copyright text:\n  ${textless.join("\n  ")}`);
    }
    throw new Error(
      `${lines.join("\n")}\n` +
        "The AppImage may not carry a library that nothing says anything about. Install it from the " +
        "distribution instead of copying it in, or put its text into bionodulo/licenses/ with a row in " +
        "THIRD_PARTY_NOTICES.md and name it here."
    );
  }
  return libraries;
}

/** Refuse a bundle that holds a library the recorded names, and so the list inside the AppImage, leave out. */
export function checkAgainstRecorded(files, recorded) {
  const unrecorded = files.filter((file) => !recorded.includes(file));
  const gone = recorded.filter((file) => !files.includes(file));
  if (gone.length) {
    // The list says too much then, which hides nothing from anyone.
    console.warn(`[appimage-contents] recorded, but not in the bundle:\n  ${gone.join("\n  ")}`);
  }
  if (unrecorded.length) {
    throw new Error(
      `The bundle holds libraries that desktop/${path.basename(RECORDED_LISTING)} does not name, so the list inside the ` +
        `AppImage leaves them out:\n  ${unrecorded.join("\n  ")}\nAdd these names to that file and build again.`
    );
  }
}

const cell = (text) => String(text).replaceAll("|", "\\|").replaceAll("\n", " ");

/** The list as Markdown. A copyright text that several packages share stands there once. */
export function contentsList(libraries, { source }) {
  const rows = libraries.map((library) =>
    `| ${[library.file, library.package, library.version, library.licenses.join(", ") || "see the text", library.source]
      .map(cell)
      .join(" | ")} |`
  );
  const usedBy = new Map();
  for (const library of libraries) {
    const key = `${library.package} ${library.version}`;
    usedBy.set(library.copyright, [...new Set([...(usedBy.get(library.copyright) ?? []), key])]);
  }
  const sections = [...usedBy].map(([text, users]) => `### ${users.join(", ")}\n\n\`\`\`\`\`text\n${text}\n\`\`\`\`\``);
  return [
    "# System libraries in the BioNodulo AppImage",
    "Made by `desktop/scripts/appimage-contents.mjs` when the Linux installer was built. The AppImage runs on other " +
      "distributions than the one it was built on, so it carries GTK, WebKitGTK and the libraries those open with it. " +
      `The names come from ${source}; version, licence and text come from the package each library belongs to on the ` +
      "build machine, and the code of each is at the address in the table. WebKitGTK is in part under the Lesser GPL: " +
      "whoever has this AppImage may replace that library with another build of it, and the address in its row leads " +
      "to the source code that permission needs.",
    ["## Libraries", "", "| Library | Package | Version | License | Source |", "| --- | --- | --- | --- | --- |", ...rows].join("\n"),
    "## Copyright and license texts",
    ...sections,
    "",
  ].join("\n\n").trimEnd() + "\n";
}

/**
 * The package that an answer of `dpkg-query --search` names first. A package
 * that can be installed for several architectures carries one behind its name
 * ("libx11-6:amd64: /usr/lib/..."), several owners stand in a row with commas,
 * and a diversion is a line about who moved the file, not about who owns it.
 */
export function packageOf(answer) {
  const line = answer.split("\n").find((entry) => entry.includes(": /") && !entry.startsWith("diversion by "));
  return line ? line.slice(0, line.indexOf(": /")).split(",")[0].split(":")[0].trim() || null : null;
}

/** Answers of the build machine's package manager, each package asked once. */
export function dpkgAnswers() {
  const run = (args) => spawnSync("dpkg-query", args, { encoding: "utf8", maxBuffer: 2 ** 26 });
  const owners = new Map();
  const details = new Map();
  const texts = new Map();
  return {
    owner(file) {
      if (!owners.has(file)) {
        const { status, stdout } = run(["--search", `*/${file}`]);
        owners.set(file, status === 0 ? packageOf(stdout) : null);
      }
      return owners.get(file);
    },
    details(pkg) {
      if (!details.has(pkg)) {
        const { stdout } = run(["--show", "--showformat=${Version}\\n${Homepage}", pkg]);
        const [version = "", homepage = ""] = stdout.split("\n");
        details.set(pkg, { version: version.trim(), homepage: homepage.trim() });
      }
      return details.get(pkg);
    },
    copyright(pkg) {
      if (!texts.has(pkg)) {
        const file = `/usr/share/doc/${pkg}/copyright`;
        texts.set(pkg, existsSync(file) ? readFileSync(file, "utf8") : null);
      }
      return texts.get(pkg);
    },
  };
}

function main(argv) {
  const value = (flag) => {
    const at = argv.indexOf(flag);
    return at === -1 ? null : argv[at + 1];
  };
  const appdir = value("--appdir");
  const listing = value("--listing") ?? (appdir ? null : RECORDED_LISTING);
  const out = value("--out") ?? STAGED_BACKEND;
  if (process.platform !== "linux") {
    console.log("[appimage-contents] only the Linux build carries system libraries; nothing to write");
    return;
  }
  const files = appdir ? libraryFiles(filesUnder(appdir)) : recordedLibraries(listing);
  if (!files.length) throw new Error(`No library found in ${appdir ?? listing}; the layout of the bundle changed.`);
  if (!existsSync(path.join(out, "LICENSE"))) {
    throw new Error(`${out} holds no LICENSE: run prepare-backend.mjs first, or name the staged backend with --out.`);
  }
  const libraries = describeLibraries(files, dpkgAnswers(), { strict: Boolean(appdir) });
  if (!libraries.length) throw new Error(`No library of ${appdir ?? listing} belongs to a package of this machine.`);
  const where = path.join(out, LIST_NAME);
  writeFileSync(where, contentsList(libraries, { source: appdir ? "the AppDir of this build" : path.basename(listing) }));
  console.log(`[appimage-contents] ${libraries.length} system libraries -> ${where}`);
  if (appdir) checkAgainstRecorded(files, recordedLibraries());
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  try {
    main(process.argv.slice(2));
  } catch (error) {
    console.error("[appimage-contents] FAILED:", error.message);
    process.exitCode = 1;
  }
}
