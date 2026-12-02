const assert = require("node:assert/strict");
const {test} = require("node:test");
const fs = require("node:fs");
const vm = require("node:vm");
const path = require("node:path");

const source = fs.readFileSync(path.join(__dirname, "..", "static", "js", "admin-updates.js"), "utf8");

function setup(responses, initialStorage = {}) {
  const ids = ["updatesMessage", "updatesSignIn", "updatesActive", "updatesPrevious",
    "updatesJob", "updatesCheck", "updatesPackage", "updatesDetails", "updatesApply",
    "updatesDialog", "updatesConfirmText", "updatesConfirm", "updatesCancel",
    "updatesResolve", "updatesResolveDialog", "updatesResolveCancel", "updatesResolveConfirm",
    "updatesShare", "updatesShareCopy", "updatesAll"];
  const elements = {};
  class Element {
    constructor(id) { this.id = id; this.textContent = ""; this.hidden = false; this.disabled = false; this.value = ""; this.children = []; this.listeners = {}; }
    addEventListener(event, callback) { this.listeners[event] = callback; }
    appendChild(child) { this.children.push(child); return child; }
    replaceChildren(...children) { this.children = children; }
    focus() { this.focused = true; }
    select() { this.selected = true; }
    showModal() { this.open = true; }
    close() { this.open = false; this.listeners.close?.(); }
    async fire(event, detail = {}) { return this.listeners[event]?.({preventDefault() {}, ...detail}); }
  }
  ids.forEach(id => { elements[id] = new Element(id); });
  const storage = new Map(Object.entries(initialStorage));
  const calls = [];
  const timers = new Map();
  let nextTimer = 1;
  const document = {getElementById: id => elements[id], createElement: tag => new Element(tag), execCommand: command => command === "copy"};
  const context = {
    document, console, crypto: {getRandomValues: bytes => bytes.fill(42)},
    sessionStorage: {getItem: key => storage.get(key) || null, setItem: (key, value) => storage.set(key, value), removeItem: key => storage.delete(key)},
    setTimeout: callback => { const id = nextTimer++; timers.set(id, callback); return id; },
    clearTimeout: id => timers.delete(id),
    fetch: async (url, options) => {
      calls.push({url, options});
      const response = responses.shift();
      if (response instanceof Error) throw response;
      if (!response) throw new Error("Unexpected request");
      return {status: response.status ?? 200, ok: (response.status ?? 200) < 400,
        headers: {get: () => response.contentType ?? "application/json"},
        json: async () => { if (response.invalid) throw new Error("bad json"); return response.body; }};
    }
  };
  vm.createContext(context);
  vm.runInContext(source, context);
  return {elements, storage, calls, timers, updates: vm.runInContext("AdminUpdates", context),
    async tick() { const [id, callback] = timers.entries().next().value; timers.delete(id); await callback(); }};
}

const status = {available: true, active: {ui: "1", backend: "2"}, previous: null, currentJob: null, lastJob: null, csrfToken: "csrf"};
const packageData = {type: "ui", version: "<img src=x onerror=alert(1)>", checksum: "sha", notes: "<script>bad</script>", compatible: true, reason: ""};

test("supervisor package requires selection and confirmation", async () => {
  const supervisor = {type: "supervisor", version: "1.0.1", checksum: "a".repeat(64),
    compatible: true, notes: "Fixture", reason: ""};
  const app = setup([{body: {...status, supervisorUpdateAvailable: true}}, {body: {packages: [supervisor], recommendation: null}},
    {status: 202, body: {jobId: "job", job: {id: "job", type: "supervisor", version: "1.0.1", state: "queued"}}}]);
  await app.updates.open();
  await app.elements.updatesCheck.fire("click");
  assert.equal(JSON.parse(app.calls[1].options.body).includeSupervisor, true);
  assert.match(app.elements.updatesMessage.textContent, /select a package/i);
  assert.match(app.elements.updatesPackage.children[1].textContent, /Supervisor/);
  app.elements.updatesPackage.value = "0";
  await app.elements.updatesPackage.fire("change");
  await app.elements.updatesApply.fire("click");
  assert.match(app.elements.updatesConfirmText.textContent, /Supervisor.*1\.0\.1/);
  assert.equal(app.calls.length, 2);
  await app.elements.updatesConfirm.fire("click");
  assert.equal(JSON.parse(app.calls[2].options.body).type, "supervisor");
  assert.match(app.elements.updatesJob.textContent, /Supervisor/);
});

test("shows the verified supervisor version when reported", async () => {
  const app = setup([{body: {...status, supervisorVersion: "1.0.1"}}]);
  await app.updates.open();
  assert.match(app.elements.updatesActive.textContent, /Supervisor: 1\.0\.1/);
});

test("shows and copies the supervisor's actual release share", async () => {
  const share = "\\\\Saigon\\osv\\Operations\\public_folder\\TRINH_CAO\\SharedApps\\NPI_DATA_COLLECTION\\releases";
  const app = setup([{body: {...status, share}}]);
  await app.updates.open();
  assert.equal(app.elements.updatesShare.value, share);
  await app.elements.updatesShareCopy.fire("click");
  assert.equal(app.elements.updatesShare.selected, true);
  assert.match(app.elements.updatesMessage.textContent, /copied/i);
});

test("does not show a stale share when supervisor status has no share", async () => {
  const app = setup([{body: {...status, share: "custom share"}}, {body: status}]);
  await app.updates.open();
  await app.updates.open();
  assert.equal(app.elements.updatesShare.value, "");
  assert.equal(app.elements.updatesShareCopy.disabled, true);
});

test("recommends the checked latest pair and requires confirmation before applying", async () => {
  const checksum = "a".repeat(64);
  const pair = {format: 1, version: "1.10.0", checksum,
    ui: {version: "1.10.0", checksum}, backend: {version: "1.9.0", checksum}};
  const app = setup([{body: status}, {body: {packages: [], recommendation: pair}},
    {status: 202, body: {jobId: "job", job: {id: "job", type: "pair", version: pair.version, state: "queued"}}}]);
  await app.updates.open();
  await app.elements.updatesCheck.fire("click");
  assert.equal(app.elements.updatesPackage.value, "0");
  assert.match(app.elements.updatesDetails.textContent, /UI: 1\.10\.0.*Backend: 1\.9\.0/s);
  assert.equal(app.elements.updatesApply.disabled, false);
  await app.elements.updatesApply.fire("click");
  assert.match(app.elements.updatesConfirmText.textContent, /1\.10\.0/);
  assert.equal(app.calls.length, 2);
  await app.elements.updatesConfirm.fire("click");
  assert.equal(JSON.parse(app.calls[2].options.body).type, "pair");
  assert.equal(JSON.parse(app.calls[2].options.body).checksum, checksum);
  assert.match(app.elements.updatesJob.textContent, /Release/);
});

test("warns when newer release descriptors are invalid", async () => {
  const checksum = "a".repeat(64);
  const pair = {format: 1, version: "1.1.0", checksum,
    ui: {version: "1.1.0", checksum}, backend: {version: "1.1.0", checksum}};
  const app = setup([{body: status}, {body: {packages: [], recommendation: pair, invalidPairCount: 1}}]);
  await app.updates.open();
  await app.elements.updatesCheck.fire("click");
  assert.match(app.elements.updatesMessage.textContent, /newer.*invalid/i);
});

test("check uses CSRF, explicit selection and renders hostile text as text", async () => {
  const app = setup([{body: status}, {body: {packages: [packageData]}}]);
  await app.updates.open();
  await app.elements.updatesCheck.fire("click");
  assert.equal(app.calls[1].options.headers["X-CSRF-Token"], "csrf");
  assert.equal(app.elements.updatesPackage.value, "");
  assert.equal(app.elements.updatesApply.disabled, true);
  app.elements.updatesPackage.value = "0";
  await app.elements.updatesPackage.fire("change");
  assert.match(app.elements.updatesDetails.textContent, /<script>bad<\/script>/);
  assert.match(app.elements.updatesPackage.children[1].textContent, /<img/);
  assert.equal(app.elements.updatesApply.disabled, false);
  assert.doesNotMatch(source, /innerHTML/);
});

test("401 prompts sign-in without pretending to reconnect", async () => {
  const app = setup([{status: 401, body: {message: "expired"}}]);
  await app.updates.open();
  assert.equal(app.elements.updatesSignIn.hidden, false);
  assert.match(app.elements.updatesMessage.textContent, /sign in/i);
  assert.equal(app.elements.updatesCheck.disabled, true);
});

test("non-JSON and HTTP errors never look like successful checks", async () => {
  const app = setup([{body: status}, {contentType: "text/html", body: {packages: []}}, {status: 503, body: {message: "Share unavailable"}}]);
  await app.updates.open();
  await app.elements.updatesCheck.fire("click");
  assert.match(app.elements.updatesMessage.textContent, /response/i);
  await app.elements.updatesCheck.fire("click");
  assert.match(app.elements.updatesMessage.textContent, /Share unavailable/);
});

test("uncertain apply is persisted and reopening never resubmits", async () => {
  const app = setup([{body: status}, {body: {packages: [packageData]}}, new Error("offline"), {body: status}]);
  await app.updates.open();
  await app.elements.updatesCheck.fire("click");
  app.elements.updatesPackage.value = "0";
  await app.elements.updatesPackage.fire("change");
  await app.elements.updatesApply.fire("click");
  assert.equal(app.elements.updatesDialog.open, true);
  await app.elements.updatesConfirm.fire("click");
  assert.equal(app.calls.filter(call => call.url.endsWith("/apply")).length, 1);
  const stored = JSON.stringify([...app.storage.values()]);
  assert.match(stored, /2a2a2a2a/);
  assert.doesNotMatch(stored, /csrf/);
  await app.updates.open();
  assert.equal(app.calls.filter(call => call.url.endsWith("/apply")).length, 1);
  assert.equal(app.elements.updatesApply.disabled, true);
});

test("ordinary app disables check with an explanation", async () => {
  const app = setup([{body: {...status, available: false, message: "Supervisor not running"}}]);
  await app.updates.open();
  assert.equal(app.elements.updatesCheck.disabled, true);
  assert.match(app.elements.updatesMessage.textContent, /Supervisor not running/);
});

test("accepted job survives restart, polls without posting and shows actual versions", async () => {
  const running = {id: "job/1", type: "ui", version: "3", state: "running", message: "Restarting", actor: "admin", updatedAtUtc: "now"};
  const complete = {...running, state: "succeeded", message: "Done"};
  const app = setup([
    {body: status},
    {body: {packages: [{...packageData, version: "3"}]}},
    {status: 202, body: {jobId: running.id, job: running}},
    new Error("offline"),
    {body: {job: complete}},
    {body: {...status, active: {ui: "3", backend: "2"}, lastJob: complete}},
  ]);
  await app.updates.open();
  await app.elements.updatesCheck.fire("click");
  app.elements.updatesPackage.value = "0";
  await app.elements.updatesPackage.fire("change");
  await app.elements.updatesApply.fire("click");
  await app.elements.updatesConfirm.fire("click");
  assert.equal(app.calls[2].options.headers["X-CSRF-Token"], "csrf");
  assert.equal(JSON.parse(app.calls[2].options.body).checksum, "sha");
  assert.match(JSON.parse(app.calls[2].options.body).idempotencyKey, /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/);
  await app.tick();
  assert.match(app.elements.updatesMessage.textContent, /reconnecting/i);
  await app.tick();
  assert.match(app.elements.updatesJob.textContent, /succeeded/);
  assert.match(app.elements.updatesActive.textContent, /UI: 3/);
  assert.equal(app.calls.filter(call => call.url.endsWith("/apply")).length, 1);
  assert.ok(app.calls.some(call => call.url.endsWith("/jobs/job%2F1")));
  assert.equal(app.storage.size, 0);
});

test("unknown submission cannot be mistaken for an unrelated matching job", async () => {
  const running = {id: "other", type: "ui", version: "3", state: "running"};
  const stored = JSON.stringify({idempotencyKey: "intent", type: "ui", version: "3"});
  const app = setup([{body: {...status, currentJob: running}}], {"admin-update-intent": stored});
  await app.updates.open();
  assert.equal(JSON.parse(app.storage.get("admin-update-intent")).jobId, undefined);
  assert.equal(app.elements.updatesResolve.disabled, true);
  assert.match(app.elements.updatesMessage.textContent, /uncertain/i);
});

test("incompatible package and unexpected apply status cannot claim success", async () => {
  const app = setup([{body: status}, {body: {packages: [{...packageData, compatible: false, reason: "Wrong backend"}]}}]);
  await app.updates.open();
  await app.elements.updatesCheck.fire("click");
  app.elements.updatesPackage.value = "0";
  await app.elements.updatesPackage.fire("change");
  assert.equal(app.elements.updatesApply.disabled, true);
  assert.match(app.elements.updatesDetails.textContent, /Wrong backend/);
});

test("unexpected successful apply status is treated as uncertain", async () => {
  const app = setup([{body: status}, {body: {packages: [packageData]}},
    {status: 200, body: {jobId: "job", job: {id: "job", state: "running"}}}]);
  await app.updates.open();
  await app.elements.updatesCheck.fire("click");
  app.elements.updatesPackage.value = "0";
  await app.elements.updatesPackage.fire("change");
  await app.elements.updatesApply.fire("click");
  await app.elements.updatesConfirm.fire("click");
  assert.match(app.elements.updatesMessage.textContent, /uncertain/i);
  assert.ok(app.storage.size);
  assert.equal(app.calls.filter(call => call.url.endsWith("/apply")).length, 1);
});

test("reconnect retries are bounded and never repeat an apply", async () => {
  const saved = JSON.stringify({idempotencyKey: "key", jobId: "job"});
  const app = setup([{body: status}, ...Array.from({length: 9}, () => new Error("offline"))],
    {"admin-update-intent": saved});
  await app.updates.open();
  for (let count = 0; count < 9; count++) await app.tick();
  assert.equal(app.timers.size, 0);
  assert.match(app.elements.updatesMessage.textContent, /exhausted/i);
  assert.equal(app.calls.filter(call => call.url.endsWith("/apply")).length, 0);
  assert.equal(app.storage.get("admin-update-intent"), saved);
});

test("authentication loss while polling prompts sign-in and stops retries", async () => {
  const saved = JSON.stringify({idempotencyKey: "key", jobId: "job"});
  const app = setup([{body: status}, {status: 401, body: {message: "expired"}}],
    {"admin-update-intent": saved});
  await app.updates.open();
  await app.tick();
  assert.equal(app.elements.updatesSignIn.hidden, false);
  assert.match(app.elements.updatesMessage.textContent, /sign in/i);
  assert.equal(app.timers.size, 0);
  assert.equal(app.storage.get("admin-update-intent"), saved);
});

test("after an uncertain outcome explicit retry reuses original idempotency key", async () => {
  const app = setup([{body: status}, {body: {packages: [packageData]}}, new Error("offline"), {body: status},
    {status: 202, body: {jobId: "job", job: {id: "job", type: "ui", version: packageData.version, state: "running"}}}]);
  await app.updates.open();
  await app.elements.updatesCheck.fire("click");
  app.elements.updatesPackage.value = "0";
  await app.elements.updatesPackage.fire("change");
  await app.elements.updatesApply.fire("click");
  await app.elements.updatesConfirm.fire("click");
  const original = JSON.parse(app.calls[2].options.body);
  await app.updates.open();
  await app.elements.updatesResolve.fire("click");
  assert.equal(app.elements.updatesResolveDialog.open, true);
  await app.elements.updatesResolveConfirm.fire("click");
  const retry = JSON.parse(app.calls[4].options.body);
  assert.equal(retry.idempotencyKey, original.idempotencyKey);
  assert.equal(retry.checksum, original.checksum);
  assert.equal(app.calls.filter(call => call.url.endsWith("/apply")).length, 2);
});

test("Escape cancels the update confirmation and restores focus without submitting", async () => {
  const app = setup([{body: status}, {body: {packages: [packageData]}}]);
  await app.updates.open();
  await app.elements.updatesCheck.fire("click");
  app.elements.updatesPackage.value = "0";
  await app.elements.updatesPackage.fire("change");
  await app.elements.updatesApply.fire("click");
  assert.equal(app.elements.updatesCancel.focused, true);
  let prevented = false;
  await app.elements.updatesDialog.fire("keydown", {
    key: "Escape", preventDefault() { prevented = true; }
  });
  assert.equal(prevented, true);
  assert.equal(app.elements.updatesDialog.open, false);
  assert.equal(app.elements.updatesApply.focused, true);
  assert.equal(app.calls.filter(call => call.url.endsWith("/apply")).length, 0);
});

const sum = "a".repeat(64);
const nextPair = {format: 1, version: "1.1.5", checksum: sum,
  ui: {version: "1.1.5", checksum: sum}, backend: {version: "1.1.5", checksum: sum}};
const nextSupervisor = {type: "supervisor", version: "1.0.1", checksum: sum, compatible: true, notes: "", reason: ""};
const supervised = {...status, supervisorUpdateAvailable: true, supervisorVersion: "1.0.0"};

test("Update all installs the supervisor, then the release, after one confirmation", async () => {
  const first = {id: "j1", type: "supervisor", version: "1.0.1", state: "running"};
  const app = setup([
    {body: supervised},
    {body: {packages: [nextSupervisor], recommendation: nextPair}},
    {status: 202, body: {jobId: "j1", job: first}},
    {body: {job: {...first, state: "succeeded"}}},
    {body: {...supervised, supervisorVersion: "1.0.1", lastJob: {...first, state: "succeeded"}}},
    {body: {packages: [nextSupervisor], recommendation: nextPair}},
    {status: 202, body: {jobId: "j2", job: {id: "j2", type: "pair", version: "1.1.5", state: "running"}}},
  ]);
  await app.updates.open();
  await app.elements.updatesAll.fire("click");
  assert.match(app.elements.updatesConfirmText.textContent, /Supervisor 1\.0\.1, then release 1\.1\.5/);
  await app.elements.updatesConfirm.fire("click");
  await app.tick();
  const applied = app.calls.filter(call => call.url.endsWith("/apply")).map(call => JSON.parse(call.options.body));
  assert.deepEqual(applied.map(item => item.type), ["supervisor", "pair"]);
  assert.notEqual(applied[0].idempotencyKey, undefined);
  assert.match(app.elements.updatesJob.textContent, /Release 1\.1\.5/);
});

test("Update all stops when a step does not succeed", async () => {
  const first = {id: "j1", type: "supervisor", version: "1.0.1", state: "running"};
  const app = setup([
    {body: supervised},
    {body: {packages: [nextSupervisor], recommendation: nextPair}},
    {status: 202, body: {jobId: "j1", job: first}},
    {body: {job: {...first, state: "rolled_back"}}},
    {body: {...supervised, lastJob: {...first, state: "rolled_back"}}},
  ]);
  await app.updates.open();
  await app.elements.updatesAll.fire("click");
  await app.elements.updatesConfirm.fire("click");
  await app.tick();
  assert.equal(app.calls.filter(call => call.url.endsWith("/apply")).length, 1);
  assert.match(app.elements.updatesMessage.textContent, /stopped/i);
  assert.equal(app.storage.size, 0);
});

test("Update all reports when nothing is newer and does not open the dialog", async () => {
  const app = setup([{body: supervised}, {body: {packages: [{...nextSupervisor, version: "1.0.0"}], recommendation: null}}]);
  await app.updates.open();
  await app.elements.updatesAll.fire("click");
  assert.match(app.elements.updatesMessage.textContent, /up to date/i);
  assert.notEqual(app.elements.updatesDialog.open, true);
});
