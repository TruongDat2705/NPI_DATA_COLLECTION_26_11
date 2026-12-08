const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function makeControl() {
  return {
    value: "",
    checked: false,
    disabled: false,
    hidden: false,
    dataset: {},
    style: {},
    className: "",
    textContent: "",
    classList: {
      toggle() {},
      contains() { return false; },
    },
    addEventListener() {},
    closest() { return null; },
    querySelector() { return null; },
    querySelectorAll() { return []; },
  };
}

(async () => {
  const work = {innerHTML: "", querySelectorAll() { return []; }};
  const fetchCalls = [];
  let dialogOpenOptions = null;
  let editDialogOptions = null;

  const elements = {
    work,
    combinedGroupName: makeControl(),
    combinedLot: makeControl(),
    combinedQty: makeControl(),
    combinedLaserscribe: makeControl(),
    combinedBuild: makeControl(),
    combinedOtherBuild: makeControl(),
    combinedPriority: makeControl(),
    combinedDate: makeControl(),
    combinedNote: makeControl(),
  };

  const context = {
    role: "owner",
    activeOperators: [{user_id: 21, display_name: "Op 1"}],
    workspaceListSequence: 1,
    productData: {
      package: {PackageCode: "APM"},
      product: {ProductCode: "APM16", ProductName: "APM16"},
      processes: [
        {
          ProcessCode: "WIRE_BOND",
          ProcessName: "Wire Bond",
          ProcessOrder: 1,
          DataCollection: [{DataCode: "PULL", DataName: "Pull Force", SampleSize: "30"}],
        },
      ],
    },
    confirm: () => true,
    E: escapeHtml,
    J: v => escapeHtml(JSON.stringify(v ?? "")),
    escapeHtml,
    loadActiveOperators: async () => [],
    openAddProcessDialog(productCode, options) {
      dialogOpenOptions = {productCode, options};
    },
    openEditProcessDialog(productCode, proc, options) {
      editDialogOptions = {productCode, proc, options};
    },
    async fetchJson(url, options) {
      fetchCalls.push({url, options});
      if (url === "/api/admin/process-templates") {
        return {templates: [], fixedProfiles: []};
      }
      return {};
    },
    document: {
      getElementById(id) { return elements[id] || null; },
      querySelector() { return null; },
      querySelectorAll() { return []; },
    },
  };

  vm.createContext(context);
  vm.runInContext(fs.readFileSync("static/js/combined-requests.js", "utf8"), context);

  await context.openCombinedRequestBuilder();
  assert.match(work.innerHTML, /openAddProcessFromCombinedWizard/);
  assert.match(work.innerHTML, /editCombinedWizardProcess/);
  assert.match(work.innerHTML, /removeCombinedWizardProcess/);

  // 1. Add temporary process in Create Request -> never hits /api/requirements/.../processes
  context.openAddProcessFromCombinedWizard();
  assert.equal(dialogOpenOptions.productCode, "APM16");
  assert.equal(dialogOpenOptions.options.temporary, true);

  await dialogOpenOptions.options.onTemporarySubmit({
    ProcessCode: "TEMP_XSS_<STEP>",
    ProcessName: "Temp <Step>",
    ProcessOrder: 2,
    DataCollection: [],
    _temporary: true,
  });
  assert.equal(
    fetchCalls.some(c => c.url.includes("/api/requirements/")),
    false,
    "Temporary add must not persist to Data Requirements API",
  );
  assert.equal(context.productData.processes.length, 2);
  assert.match(work.innerHTML, /Temp &lt;Step&gt;/);
  assert.match(work.innerHTML, /Request only/);

  // 2. Edit temporary process -> temporary: true, updates in-memory draft only
  context.editCombinedWizardProcess(1);
  assert.equal(editDialogOptions.options.temporary, true);
  await editDialogOptions.options.onTemporarySubmit({
    ProcessCode: "TEMP_RENAMED",
    ProcessName: "Temp Renamed",
    ProcessOrder: 2,
    _temporary: true,
  });
  assert.equal(context.productData.processes[1].ProcessCode, "TEMP_RENAMED");
  assert.equal(context.productData.processes[1].ProcessName, "Temp Renamed");

  // 3. Remove process from Create Request -> removes from draft only, never calls DELETE API
  await context.removeCombinedWizardProcess(1);
  assert.equal(context.productData.processes.length, 1);
  assert.equal(
    fetchCalls.some(c => c.url.includes("/api/requirements/")),
    false,
    "Temporary remove must not delete from Data Requirements API",
  );

  console.log("Temporary process wizard add/edit/remove tests passed.");
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
