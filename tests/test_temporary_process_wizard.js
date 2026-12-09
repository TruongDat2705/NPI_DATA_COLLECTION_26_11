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
  assert.match(work.innerHTML, /uploadCombinedWizardProcessTemplate/);

  // 4. openAddProcessDialog renders Excel template inputs and uploads them on temporary submit
  let modalBody = null;
  const dlg = {
    open: false,
    showModal() { this.open = true; },
    close() { this.open = false; },
    querySelector(sel) {
      if (sel === ".catalog-modal-body") return modalBody;
      return {textContent: "", addEventListener() {}};
    },
    addEventListener() {},
  };
  modalBody = {innerHTML: ""};
  const modalFetchCalls = [];
  let submittedTemp = null;
  const formListeners = {};
  const tplFiles = [{name: "temp_step_form.xlsx"}];
  const modalEls = {
    addProcessDialog: dlg,
    newProcessItemsBody: null,
    addProcessItemRowBtn: {addEventListener() {}},
    addProcessForm: {
      addEventListener(ev, fn) { formListeners[ev] = fn; },
    },
    addProcessFeedback: {className: "", textContent: ""},
    newProcessCodeInput: {value: "TEMP_TPL_STEP"},
    newProcessNameInput: {value: "Temp Template Step"},
    newProcessOrderInput: {value: "4"},
    newProcessTemplateName: {value: "Step Custom Form"},
    newProcessTemplateFiles: {files: tplFiles},
  };
  const reqContext = {
    role: "owner",
    FormData: class {
      constructor() { this.entries = []; }
      append(k, v) { this.entries.push([k, v]); }
    },
    E: escapeHtml,
    J: v => escapeHtml(JSON.stringify(v ?? "")),
    document: {
      getElementById(id) { return modalEls[id] || null; },
      createElement() { return dlg; },
      body: {appendChild() {}},
    },
    async fetchJson(url, opts) {
      modalFetchCalls.push({url, opts});
      return {templates: [{templateId: "TPL-TEMP-1"}]};
    },
  };
  vm.createContext(reqContext);
  vm.runInContext(fs.readFileSync("static/js/requirements.js", "utf8"), reqContext);

  await reqContext.openAddProcessDialog("APM16", {
    temporary: true,
    nextOrder: 4,
    existingCodes: ["WIRE_BOND"],
    async onTemporarySubmit(payload) { submittedTemp = payload; },
  });
  assert.match(modalBody.innerHTML, /id="newProcessTemplateFiles"/);
  assert.match(modalBody.innerHTML, /id="newProcessTemplateName"/);

  await formListeners.submit({preventDefault() {}});
  assert.equal(modalFetchCalls.length, 1);
  assert.equal(modalFetchCalls[0].url, "/api/admin/process-templates");
  assert.equal(modalFetchCalls.some(c => c.url.includes("/api/requirements/")), false);
  assert.deepEqual([...submittedTemp._preselectedTemplateIds], ["TPL-TEMP-1"]);

  // 5. loadCombinedTemplateAvailability auto-checks _preselectedTemplateIds
  const selectorEl = {
    hidden: true,
    innerHTML: "",
    querySelectorAll() { return []; },
  };
  const actionsWrap = {hidden: true};
  const statusEl = {textContent: ""};
  const previewBtn = {disabled: true, hidden: true, dataset: {}};
  context.productData.processes = [{
    ProcessCode: "TEMP_TPL_STEP",
    ProcessName: "Temp Template Step",
    _preselectedTemplateIds: ["TPL-TEMP-1"],
  }];
  const origQuerySelector = context.document.querySelector;
  context.document.querySelector = sel => {
    if (sel === '.combined-template-selector[data-process-index="0"]') return selectorEl;
    if (sel === '.combined-template-actions[data-process-index="0"]') return actionsWrap;
    if (sel === '.combined-template-status[data-process-index="0"]') return statusEl;
    if (sel === '.combined-template-preview-button[data-process-index="0"]') return previewBtn;
    return origQuerySelector(sel);
  };
  context.fetchJson = async url => {
    if (url === "/api/admin/process-templates") {
      return {
        templates: [{
          productCode: "APM16",
          processCode: "TEMP_TPL_STEP",
          templateId: "TPL-TEMP-1",
          templateName: "Step Custom Form",
          fileName: "temp_step_form.xlsx",
        }, {
          productCode: "APM16",
          processCode: "TEMP_TPL_STEP",
          templateId: "TPL-OLDER",
          templateName: "Older Form",
          fileName: "older.xlsx",
        }],
        fixedProfiles: [],
      };
    }
    return {};
  };
  await context.loadCombinedTemplateAvailability();
  assert.match(selectorEl.innerHTML, /value="TPL-TEMP-1" checked/);
  assert.doesNotMatch(selectorEl.innerHTML, /value="TPL-OLDER" checked/);
  assert.match(selectorEl.innerHTML, /deleteCombinedWizardProcessTemplate/);

  // 6. deleteCombinedWizardProcessTemplate sends DELETE API and refreshes availability
  const deleteCalls = [];
  let deleted = false;
  context.fetchJson = async (url, opts = {}) => {
    deleteCalls.push({url, opts});
    if (opts.method === "DELETE") {
      deleted = true;
      return {status: "COMPLETED"};
    }
    if (url === "/api/admin/process-templates") {
      return {
        templates: deleted ? [{
          productCode: "APM16",
          processCode: "TEMP_TPL_STEP",
          templateId: "TPL-OLDER",
          templateName: "Older Form",
          fileName: "older.xlsx",
        }] : [],
        fixedProfiles: [],
      };
    }
    return {};
  };
  await context.deleteCombinedWizardProcessTemplate(0, "TPL-TEMP-1", "Step Custom Form");
  assert.ok(
    deleteCalls.some(
      c => c.opts.method === "DELETE"
        && c.url === "/api/admin/process-templates/APM16/TEMP_TPL_STEP/TPL-TEMP-1"
    ),
    "Expected DELETE call for TPL-TEMP-1",
  );
  assert.doesNotMatch(selectorEl.innerHTML, /TPL-TEMP-1/);
  assert.match(selectorEl.innerHTML, /TPL-OLDER/);

  console.log("Temporary process wizard add/edit/remove & template upload tests passed.");
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
