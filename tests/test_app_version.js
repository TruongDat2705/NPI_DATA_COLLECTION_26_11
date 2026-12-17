const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const root = path.join(__dirname, "..");
const source = fs.readFileSync(path.join(root, "static", "js", "app-version.js"), "utf8");

async function render({ ui = "1.0.1", backend = "1.0.0", loaded = "1.0.1", ok = true, error } = {}) {
  const badge = { textContent: "", title: "" };
  const logs = [];
  const requests = [];
  const context = {
    document: {
      currentScript: { src: `http://localhost/static/js/app-version.js${loaded ? `?ui=${loaded}` : ""}` },
      getElementById: () => badge,
    },
    URL, AbortController, setTimeout, clearTimeout,
    console: { error: (...args) => logs.push(args) },
    fetch: async (...args) => {
      requests.push(args);
      if (error) throw new Error(error);
      return { ok, status: ok ? 200 : 503, headers: new Map([["X-NPI-UI", ui], ["X-NPI-Backend", backend]]) };
    },
  };
  await vm.runInNewContext(source, context);
  return { badge, logs, requests };
}

test("all entry pages include one compact accessible version badge and shared script", () => {
  for (const page of ["index", "admin", "login", "register"]) {
    const html = fs.readFileSync(path.join(root, "static", `${page}.html`), "utf8");
    assert.equal((html.match(/id="appVersion"/g) || []).length, 1);
    assert.match(html, /id="appVersion"[^>]*role="status"/);
    assert.match(html, /src="\/static\/js\/app-version\.js"/);
  }
});

test("shows loaded UI and host Backend versions without hardcoded release identity", async () => {
  const { badge, requests, logs } = await render({ ui: "2.3.4", backend: "2.2.0", loaded: "2.3.4" });
  assert.equal(badge.textContent, "UI v2.3.4 · Backend v2.2.0");
  assert.equal(requests[0][0], "/login");
  assert.equal(requests[0][1].method, "HEAD");
  assert.equal(requests[0][1].cache, "no-store");
  assert.ok(requests[0][1].signal instanceof AbortSignal);
  assert.equal(logs.length, 0);
});

test("one App version when page and host agree", async () => {
  const { badge } = await render({ backend: "1.0.1" });
  assert.equal(badge.textContent, "App v1.0.1");
});

test("does not relabel already loaded UI when host changes version", async () => {
  const { badge } = await render({ ui: "1.0.2" });
  assert.equal(badge.textContent, "UI v1.0.1 · Backend v1.0.0 · Reload for UI v1.0.2");
});

test("ordinary development without supervised headers is labeled explicitly", async () => {
  const { badge } = await render({ ui: null, backend: null, loaded: null });
  assert.equal(badge.textContent, "Local development · Unversioned host");
});

test("missing or malicious version headers cannot look like a valid running release", async () => {
  for (const ui of [null, "<img src=x>", "1.0", "1.0.0\n"]) {
    const { badge, logs } = await render({ ui });
    assert.equal(badge.textContent, "UI v1.0.1 · Host version unavailable");
    assert.equal(logs.length, 1);
  }
});

test("network and HTTP errors show unavailability instead of a success-shaped fallback", async () => {
  for (const options of [{ error: "offline" }, { ok: false }]) {
    const { badge, logs } = await render(options);
    assert.equal(badge.textContent, "UI v1.0.1 · Host version unavailable");
    assert.equal(logs.length, 1);
  }
});
