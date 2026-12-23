// Checks of the NSIS installer hooks that no build on this machine can run:
// the order in which the post-install step decides whether to touch WSL, and
// the guard of the uninstall step. The checks go by position in each macro,
// so a skip or a question placed after the step it guards fails them.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

const desktop = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const hooks = readFileSync(path.join(desktop, "src-tauri", "windows", "hooks.nsh"), "utf8");

/** The statements of a macro, one per entry: comments dropped, `\` continuations joined. */
function macroBody(name) {
  const start = hooks.indexOf(`!macro ${name}\n`);
  assert.ok(start >= 0, `no !macro ${name}`);
  const end = hooks.indexOf("!macroend", start);
  assert.ok(end > start, `no !macroend after ${name}`);
  const statements = [];
  let pending = "";
  for (const raw of hooks.slice(start, end).split("\n").slice(1)) {
    const line = raw.trim();
    if (!pending && (line === "" || line.startsWith(";"))) continue;
    if (line.endsWith("\\")) {
      pending += `${line.slice(0, -1).trim()} `;
      continue;
    }
    statements.push(pending + line);
    pending = "";
  }
  return statements;
}

const post = macroBody("NSIS_HOOK_POSTINSTALL");

/** Index of the first statement that contains `text` (or matches it, for a RegExp). */
function first(body, text) {
  const index = body.findIndex((s) => (text instanceof RegExp ? text.test(s) : s.includes(text)));
  assert.ok(index >= 0, `nothing in the macro holds ${text}`);
  return index;
}

/** Whether the `${If}`-style block that opens at `index` goes to `label` before its `${EndIf}`. */
function blockJumpsTo(body, index, label) {
  for (let i = index + 1; i < body.length; i++) {
    if (body[i] === "${EndIf}" || /^\$\{(If|IfNot)\}/.test(body[i])) return false;
    if (body[i] === `Goto ${label}`) return true;
  }
  return false;
}

const enable = Math.min(first(post, "--install --no-distribution"), first(post, "dism.exe"));
const askAt = () => first(post, /^MessageBox MB_YESNO/);
const END = "wsl_done";

test("an update leaves WSL as it is", () => {
  const skip = first(post, /^\$\{If\} \$UpdateMode = 1$/);
  assert.ok(blockJumpsTo(post, skip, END), "the update-mode test does not jump to the end");
  assert.ok(skip < enable, "WSL is enabled before the update-mode test");
});

test("WSL that already answers is left alone without a question", () => {
  const status = first(post, '"$3\\wsl.exe" --status');
  const answered = post.findIndex((s, i) => i > status && s === "${If} $0 == 0");
  assert.ok(answered > status, "the exit code of --status is not tested");
  assert.ok(blockJumpsTo(post, answered, END), "WSL that answers does not end the step");
  const ask = post.findIndex((s) => /^MessageBox MB_YESNO/.test(s));
  if (ask >= 0) assert.ok(answered < ask, "the question comes before the --status probe");
});

test("the person is asked first, No is the default and the silent answer, and No changes nothing", () => {
  const question = askAt();
  const ask = post[question];
  assert.match(ask, /MB_DEFBUTTON2/);
  assert.match(ask, /\/SD IDNO/);
  const yes = ask.match(/IDYES (\w+)$/);
  assert.ok(yes, `the question names no label for Yes: ${ask}`);
  assert.ok(question < enable, "WSL is enabled before the question");

  // No falls through: it must reach the end before anything is enabled or recorded.
  const declined = post.slice(question + 1);
  const goesToEnd = declined.indexOf(`Goto ${END}`);
  assert.ok(goesToEnd >= 0, "No does not jump to the end");
  for (const step of declined.slice(0, goesToEnd)) {
    assert.doesNotMatch(step, /WslRebootPending|--install|dism\.exe|MessageBox/, step);
  }
  assert.ok(first(post, `${yes[1]}:`) > question + 1 + goesToEnd, "the Yes label is not after the No branch");
  assert.ok(first(post, `${yes[1]}:`) < enable, "the Yes label is after the enabling step");
});

test("a passive or silent install does not ask and does not enable WSL", () => {
  const passive = first(post, '${GetOptions} $CMDLINE "/P" $R9');
  assert.equal(post[passive - 1], "ClearErrors", "the error flag is not cleared before the /P test");
  const notPassive = post.findIndex((s, i) => i > passive && s === "${IfNot} ${Errors}");
  assert.equal(notPassive, passive + 1, "the /P result is not tested right after GetOptions");
  assert.ok(blockJumpsTo(post, notPassive, END), "a passive install does not jump to the end");
  const question = askAt();
  assert.ok(notPassive < question, "the passive test comes after the question");

  const silent = first(post, /^(\$\{If\} \$\{Silent\}|IfSilent\b)/);
  assert.ok(blockJumpsTo(post, silent, END), "a silent install does not jump to the end");
  assert.ok(silent < question, "the silent test comes after the question");

  // The template's own name for the passive flag was never confirmed.
  assert.doesNotMatch(hooks, /\$PassiveMode/);
});

test("the uninstall hook removes the distribution only when asked and never during an update", () => {
  const pre = macroBody("NSIS_HOOK_PREUNINSTALL");
  const unregister = first(pre, "--unregister BioNodulo");
  assert.ok(first(pre, "$DeleteAppDataCheckboxState = 1") < unregister);
  assert.ok(first(pre, "$UpdateMode <> 1") < unregister);
});
