// Entry for `node --test frontend/` (the desktop package's test:frontend
// script). Recent Node versions take that argument as a file pattern, so the
// folder resolves to this file, which loads the page tests next to it. No page
// loads it.
const { readdirSync } = require("node:fs");
const path = require("node:path");
const { pathToFileURL } = require("node:url");

for (const name of readdirSync(__dirname).filter((n) => n.endsWith(".test.mjs")).sort()) {
  import(pathToFileURL(path.join(__dirname, name)).href);
}
