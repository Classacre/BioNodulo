// Runs a shell page's script against its real HTML with a minimal DOM and a
// stubbed window.__TAURI__, for the node:test files next to it. The pages are
// plain scripts with no bundler, so they are evaluated as such in a VM context.
import { readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import vm from "node:vm";

const here = path.dirname(fileURLToPath(import.meta.url));
const VOID = new Set(["meta", "input", "br", "img", "link", "hr"]);
const RAW = new Set(["script", "style", "title"]);

class TextNode {
  constructor(text) { this.nodeType = 3; this.data = text; this.parentNode = null; }
  get textContent() { return this.data; }
}

class Element {
  constructor(tagName, attributes = {}) {
    this.nodeType = 1;
    this.tagName = tagName.toUpperCase();
    this.attributes = { ...attributes };
    this.childNodes = [];
    this.parentNode = null;
    this.listeners = {};
    this.style = {};
    this.value = attributes.value ?? "";
    this.disabled = "disabled" in attributes;
    this.hidden = "hidden" in attributes;
    this.scrollTop = 0;
    this.focused = false;
    this.selected = false;
    const element = this;
    this.classList = {
      get names() { return (element.attributes.class || "").split(/\s+/).filter(Boolean); },
      set names(list) { element.attributes.class = list.join(" "); },
      contains(name) { return this.names.includes(name); },
      add(...names) { this.names = [...new Set([...this.names, ...names])]; },
      remove(...names) { this.names = this.names.filter((n) => !names.includes(n)); },
      toggle(name, force) {
        const on = force === undefined ? !this.contains(name) : Boolean(force);
        if (on) this.add(name); else this.remove(name);
        return on;
      },
    };
  }
  get id() { return this.attributes.id || ""; }
  get className() { return this.attributes.class || ""; }
  set className(value) { this.attributes.class = value; }
  get firstChild() { return this.childNodes[0] ?? null; }
  get scrollHeight() { return this.childNodes.length * 16; }
  get textContent() { return this.childNodes.map((c) => c.textContent).join(""); }
  set textContent(value) {
    for (const child of this.childNodes) child.parentNode = null;
    this.childNodes = value === "" || value == null ? [] : [new TextNode(String(value))];
  }
  getAttribute(name) { return name in this.attributes ? this.attributes[name] : null; }
  setAttribute(name, value) { this.attributes[name] = String(value); }
  appendChild(child) {
    if (child.parentNode) child.parentNode.removeChild(child);
    child.parentNode = this;
    this.childNodes.push(child);
    return child;
  }
  removeChild(child) {
    const index = this.childNodes.indexOf(child);
    if (index < 0) throw new Error("not a child");
    this.childNodes.splice(index, 1);
    child.parentNode = null;
    return child;
  }
  addEventListener(type, listener) { (this.listeners[type] ||= []).push(listener); }
  /** Dispatch a click and return what the listeners returned (promises included). */
  click() {
    if (this.disabled) return [];
    return (this.listeners.click || []).map((listener) => listener({ type: "click", target: this }));
  }
  focus() { this.focused = true; }
  select() { this.selected = true; }
  *descendants() {
    for (const child of this.childNodes) {
      if (child instanceof Element) { yield child; yield* child.descendants(); }
    }
  }
  querySelector(selector) {
    if (!selector.startsWith(".")) throw new Error(`unsupported selector ${selector}`);
    const name = selector.slice(1);
    for (const node of this.descendants()) if (node.classList.contains(name)) return node;
    return null;
  }
}

function parseAttributes(source) {
  const attributes = {};
  const pattern = /([^\s=/]+)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+)))?/g;
  for (const m of source.matchAll(pattern)) attributes[m[1].toLowerCase()] = m[2] ?? m[3] ?? m[4] ?? "";
  return attributes;
}

/** Parse the small, well-formed HTML of the shell pages into Elements. */
export function parseHtml(html) {
  const root = new Element("#document");
  const stack = [root];
  const pattern = /<!--[\s\S]*?-->|<!doctype[^>]*>|<\/([a-zA-Z0-9]+)\s*>|<([a-zA-Z0-9]+)((?:\s[^>]*)?)>|([^<]+)/gi;
  let match;
  while ((match = pattern.exec(html))) {
    const [whole, closing, opening, attrs, text] = match;
    const top = stack[stack.length - 1];
    if (text !== undefined) {
      if (text.trim()) top.appendChild(new TextNode(text));
    } else if (closing) {
      while (stack.length > 1 && stack.pop().tagName !== closing.toUpperCase());
    } else if (opening) {
      const tag = opening.toLowerCase();
      const element = new Element(tag, parseAttributes(attrs || ""));
      top.appendChild(element);
      if (RAW.has(tag)) {
        const end = html.toLowerCase().indexOf(`</${tag}>`, pattern.lastIndex);
        element.appendChild(new TextNode(html.slice(pattern.lastIndex, end)));
        pattern.lastIndex = end + tag.length + 3;
      } else if (!VOID.has(tag) && !whole.endsWith("/>")) {
        stack.push(element);
      }
    }
  }
  return root;
}

export function readPage(name) {
  return readFileSync(path.join(here, name), "utf8");
}

/** Resolve after every queued promise callback has run. */
export function flush() {
  return new Promise((resolve) => setImmediate(resolve));
}

/**
 * Load `<page>.html` and run `<page>.js` in it.
 *
 * `commands` maps a command name to a function of its arguments (its result,
 * or a thrown error, becomes the invoke promise). `search` is location.search
 * and `hash` is location.hash.
 */
export function loadPage(page, { commands = {}, search = "", hash = "", clipboard } = {}) {
  const root = parseHtml(readPage(`${page}.html`));
  const byId = new Map();
  for (const node of root.descendants()) if (node.id) byId.set(node.id, node);

  const calls = [];
  const listeners = {};
  const replaced = [];
  const document = {
    getElementById: (id) => byId.get(id) ?? null,
    createElement: (tag) => new Element(tag),
    createTextNode: (text) => new TextNode(String(text)),
  };
  const tauri = {
    core: {
      invoke: (command, args) => {
        calls.push({ command, args });
        const handler = commands[command];
        if (!handler) return Promise.reject(new Error(`no stub for ${command}`));
        try {
          return Promise.resolve(handler(args));
        } catch (error) {
          return Promise.reject(error);
        }
      },
    },
    event: {
      listen: (name, callback) => {
        (listeners[name] ||= []).push(callback);
        return Promise.resolve(() => {});
      },
    },
  };
  const context = {
    document,
    location: { search, hash, replace: (url) => replaced.push(url) },
    navigator: { clipboard },
    URLSearchParams,
    console,
    setTimeout, clearTimeout, setInterval, clearInterval,
    __TAURI__: tauri,
  };
  context.window = context;
  vm.createContext(context);
  vm.runInContext(readPage(`${page}.js`), context, { filename: `${page}.js` });

  return {
    $: (id) => byId.get(id) ?? null,
    calls,
    commandsCalled: () => calls.map((c) => c.command),
    replaced,
    emit(name, payload) {
      for (const callback of listeners[name] || []) callback({ event: name, payload });
    },
    listening: (name) => (listeners[name] || []).length > 0,
  };
}
