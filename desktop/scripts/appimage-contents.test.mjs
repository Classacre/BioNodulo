import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import os from "node:os";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";
import {
  checkAgainstRecorded,
  contentsList,
  describeLibraries,
  filesUnder,
  libraryFiles,
  licensesOf,
  packageOf,
  recordedLibraries,
  sourceOf,
} from "./appimage-contents.mjs";
import { readFileSync } from "node:fs";

const desktop = fileURLToPath(new URL("../", import.meta.url));

/** A recorded AppDir, as the listing of a built bundle has it. */
const APPDIR = [
  "AppRun",
  "bionodulo.desktop",
  "usr/bin/bionodulo",
  "usr/lib/libwebkit2gtk-4.1.so.0",
  "usr/lib/libgtk-3.so.0",
  "usr/lib/libgdk-3.so.0",
  "usr/lib/gdk-pixbuf-2.0/2.10.0/loaders/libpixbufloader-svg.so",
  "usr/lib/libgtk-3.so.0",
  "usr/lib/bionodulo-backend/bionodulo/nodes/_fast.cpython-312-x86_64-linux-gnu.so",
  "usr/lib/BioNodulo/python-embedded/lib/python3.12/lib-dynload/_ssl.cpython-312-x86_64-linux-gnu.so",
  "usr/share/icons/hicolor/128x128/apps/bionodulo.png",
];

/** What a package manager answers about those libraries. */
const PACKAGES = {
  "libwebkit2gtk-4.1.so.0": "libwebkit2gtk-4.1-0",
  "libgtk-3.so.0": "libgtk-3-0",
  "libgdk-3.so.0": "libgtk-3-0",
  "libpixbufloader-svg.so": "librsvg2-common",
};
const COPYRIGHT = {
  "libwebkit2gtk-4.1-0": "Format: https://www.debian.org/doc/packaging-manuals/copyright-format/1.0/\nSource: https://webkitgtk.org/\n\nFiles: *\nCopyright: 2000-2022 Apple Inc.\nLicense: LGPL-2.1+\n\nFiles: Source/WebCore/*\nCopyright: 2004 The WebKit authors\nLicense: BSD-2-clause\n",
  "libgtk-3-0": "Source: https://download.gnome.org/sources/gtk+/\n\nFiles: *\nCopyright: 1995-2021 the GTK team\nLicense: LGPL-2\n",
  "librsvg2-common": "Files: *\nCopyright: 2001 Ximian\nLicense: LGPL-2.1+\n",
};
const answers = (over = {}) => ({
  owner: (file) => PACKAGES[file] ?? null,
  details: (pkg) => ({ version: pkg === "libgtk-3-0" ? "3.24.33-1ubuntu2" : "2.38.6-0", homepage: "" }),
  copyright: (pkg) => COPYRIGHT[pkg] ?? null,
  ...over,
});

test("the libraries are the shared objects of the machine, not ours and not twice", () => {
  assert.deepEqual(libraryFiles(APPDIR), [
    "libgdk-3.so.0",
    "libgtk-3.so.0",
    "libpixbufloader-svg.so",
    "libwebkit2gtk-4.1.so.0",
  ]);
});

test("a listing of an AppDir on disk is read with its folders", (t) => {
  const root = mkdtempSync(path.join(os.tmpdir(), "bionodulo-appdir-"));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  mkdirSync(path.join(root, "usr/lib/gdk-pixbuf-2.0"), { recursive: true });
  writeFileSync(path.join(root, "usr/lib/libgtk-3.so.0"), "");
  writeFileSync(path.join(root, "usr/lib/gdk-pixbuf-2.0/libpixbufloader-svg.so"), "");
  writeFileSync(path.join(root, "AppRun"), "");
  assert.deepEqual(libraryFiles(filesUnder(root)), ["libgtk-3.so.0", "libpixbufloader-svg.so"]);
});

test("every library names its package, version, licences and the address of the code", () => {
  const libraries = describeLibraries(libraryFiles(APPDIR), answers());
  const list = contentsList(libraries, { source: "the AppDir of this build" });

  assert.match(list, /^\| libgtk-3\.so\.0 \| libgtk-3-0 \| 3\.24\.33-1ubuntu2 \| LGPL-2 \| https:\/\/download\.gnome\.org\/sources\/gtk\+\/ \|$/m);
  assert.match(list, /^\| libwebkit2gtk-4\.1\.so\.0 \| libwebkit2gtk-4\.1-0 \| 2\.38\.6-0 \| LGPL-2\.1\+, BSD-2-clause \| https:\/\/webkitgtk\.org\/ \|$/m);
  // The two libraries of one package share its text, which then stands once.
  assert.equal(list.match(/^### /gm).length, 3);
  assert.ok(list.includes("### libgtk-3-0 3.24.33-1ubuntu2\n\n`````text\nSource: https://download.gnome.org/sources/gtk+/"));
  // The Lesser GPL asks that the reader is told they may replace the library.
  assert.match(list, /WebKitGTK is in part under the Lesser GPL/);
});

test("a library of no package or without a text stops the build", () => {
  const unlisted = [...libraryFiles(APPDIR), "libmystery.so.3"];
  assert.throws(() => describeLibraries(unlisted, answers()), /belong to no package[\s\S]*libmystery\.so\.3/);
  assert.throws(
    () => describeLibraries(libraryFiles(APPDIR), answers({ copyright: (pkg) => (pkg === "libgtk-3-0" ? "" : COPYRIGHT[pkg]) })),
    /no copyright text[\s\S]*libgdk-3\.so\.0 \(libgtk-3-0\)[\s\S]*libgtk-3\.so\.0 \(libgtk-3-0\)/
  );
  // Before the bundle there is no AppDir, so a recorded name this machine does
  // not have says nothing; a package without a text still stops the build.
  assert.equal(describeLibraries(unlisted, answers(), { strict: false }).length, 4);
  assert.throws(
    () => describeLibraries(libraryFiles(APPDIR), answers({ copyright: () => null }), { strict: false }),
    /no copyright text/
  );
});

test("a library of the bundle that is not recorded stops the build, a recorded one that is gone does not", (t) => {
  const warned = t.mock.method(console, "warn", () => {});
  const bundle = libraryFiles(APPDIR);

  // The package manager knows this one, so only the recorded names can miss it.
  assert.throws(
    () => checkAgainstRecorded(bundle, bundle.filter((file) => file !== "libpixbufloader-svg.so")),
    /does not name[\s\S]*\n  libpixbufloader-svg\.so\n/
  );
  assert.equal(warned.mock.callCount(), 0);

  checkAgainstRecorded(bundle, [...bundle, "libold.so.1"]);
  assert.equal(warned.mock.callCount(), 1);
  assert.match(warned.mock.calls[0].arguments[0], /not in the bundle:\n  libold\.so\.1$/);

  checkAgainstRecorded(bundle, bundle);
  assert.equal(warned.mock.callCount(), 1);
});

test("the licences and the address come out of the copyright text", () => {
  assert.deepEqual(licensesOf("License: LGPL-2.1+\nLicense: BSD-2-clause\nLicense: LGPL-2.1+\n"), ["LGPL-2.1+", "BSD-2-clause"]);
  assert.equal(sourceOf("Source: https://webkitgtk.org/\n", "", "x"), "https://webkitgtk.org/");
  assert.equal(sourceOf("Source: the tarballs of the project\n", "https://gnome.org", "x"), "https://gnome.org");
  assert.match(sourceOf("", "", "libfoo"), /^https:\/\/packages\.ubuntu\.com\/search\?searchon=names&keywords=libfoo$/);
});

test("the recorded listing names WebKitGTK and the libraries it opens", () => {
  const recorded = recordedLibraries();
  assert.ok(recorded.includes("libwebkit2gtk-4.1.so.0"));
  assert.ok(recorded.includes("libgtk-3.so.0"));
  assert.ok(recorded.length > 50, `${recorded.length} libraries recorded`);
  // Comment lines are not names, and nothing of ours is in there.
  assert.ok(!recorded.some((name) => name.startsWith("#") || name.includes("cpython")));
});

test("the build runs it: before the bundle and on the AppDir of the finished one", () => {
  const config = JSON.parse(readFileSync(path.join(desktop, "src-tauri", "tauri.conf.json"), "utf8"));
  assert.match(config.build.beforeBundleCommand, /appimage-contents\.mjs/);
  const workflow = readFileSync(path.join(desktop, "..", ".github", "workflows", "desktop-release.yml"), "utf8");
  assert.match(workflow, /appimage-contents\.mjs --appdir/);
});

test("the package is read from every kind of answer dpkg gives", () => {
  // Answers of Ubuntu 22.04, the build machine. The first Linux release build
  // found no owner for any library, because of the architecture in the name.
  assert.equal(packageOf("libx11-6:amd64: /usr/lib/x86_64-linux-gnu/libX11.so.6\n"), "libx11-6");
  assert.equal(packageOf("librsvg2-common: /usr/lib/x86_64-linux-gnu/gdk-pixbuf-2.0/2.10.0/loaders/x.so\n"), "librsvg2-common");
  assert.equal(packageOf("libc6:i386, libc6:amd64: /usr/share/doc/libc6\n"), "libc6");
  assert.equal(
    packageOf(
      "diversion by libgl1 from: /usr/lib/x86_64-linux-gnu/libGL.so.1\n" +
        "diversion by libgl1 to: /usr/lib/x86_64-linux-gnu/mesa/libGL.so.1\n" +
        "libgl1:amd64: /usr/lib/x86_64-linux-gnu/libGL.so.1\n"
    ),
    "libgl1"
  );
  assert.equal(packageOf(""), null);
});

test("the app's own Python is not taken for a library of the machine", () => {
  assert.ok(!recordedLibraries().some((name) => name.includes("cpython-")));
});
