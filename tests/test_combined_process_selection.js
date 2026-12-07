const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

const items = [
  {DataCode: "D1", DataName: "Data 1"},
  {DataCode: "D2", DataName: "Data 2"},
];
const dataChecks = items.map((item, idx) => ({
  checked: false,
  dataset: {},
  classList: {add() {}},
  addEventListener() {},
  closest(sel) {
    if (sel !== ".combined-data-row") return null;
    return {
      dataset: {custom: "false", index: String(idx)},
      querySelectorAll(q) {
        if (q === "[data-field]") return [{dataset: {field: "DataCode"}, value: item.DataCode}];
        return [];
      },
    };
  },
}));
const processCheck = {checked: false};
const processBody = {
  classList: {
    hidden: true,
    add(name) { if (name === "hide") this.hidden = true; },
    remove(name) { if (name === "hide") this.hidden = false; },
    toggle(name) {
      if (name === "hide") this.hidden = !this.hidden;
      return this.hidden;
    },
  },
};
const processToggle = {
  attributes: {"aria-expanded": "false"},
  setAttribute(name, value) { this.attributes[name] = value; },
};
const panel = {
  querySelectorAll(selector) {
    return selector === ".combined-item-check" ? dataChecks : [];
  },
  querySelector(selector) {
    if (selector === ".combined-process-check") return processCheck;
    return null;
  },
};
let renderedHtml = "";
const previewInvocations = [];
const context = {
  E(value) {
    return String(value ?? "");
  },
  openProcessTemplatePreview(options) {
    previewInvocations.push(options);
  },
  productData: {
    product: {ProductCode: "PROD-1", ProductName: "Product 1"},
    processes: [{
      ProcessCode: "P1",
      ProcessName: "Process 1",
      DataCollection: items,
    }],
  },
  activeOperators: [
    {user_id: 23, display_name: "Operator One", username: "operator-one"},
    {user_id: 24, display_name: "Operator Two", username: "operator-two"},
  ],
  dataTable() {
    return '<input type="checkbox" class="item-check">';
  },
  document: {
    createElement() {
      return {addEventListener() {}, remove() {}};
    },
    getElementById(id) {
      if (id === "work") return {set innerHTML(value) { renderedHtml = value; }};
      if (id === "combined-process-body-0") return processBody;
      return null;
    },
    querySelectorAll(selector) {
      if (selector === "#work .combined-process-panel") return [panel];
      if (selector.includes(":checked")) return dataChecks.filter(input => input.checked);
      if (selector.includes(".combined-item-check")) return dataChecks;
      return [];
    },
    querySelector(selector) {
      if (selector === '.combined-process-toggle[aria-controls="combined-process-body-0"]') {
        return processToggle;
      }
      if (selector === '.combined-process-check[data-process-index="0"]') {
        return processCheck;
      }
      if (selector === '.combined-item-check[data-process-index="0"]') {
        return dataChecks[0];
      }
      return null;
    },
  },
  async loadActiveOperators() {
    return [];
  },
};
vm.createContext(context);
vm.runInContext(fs.readFileSync("static/js/workspace-requests.js", "utf8"), context);
vm.runInContext(fs.readFileSync("static/js/combined-request-wizard.js", "utf8"), context);
vm.runInContext(
  fs.readFileSync("static/js/combined-requests.js", "utf8"),
  context,
);

(async () => {
  await context.openCombinedRequestBuilder();
  assert.match(
    renderedHtml,
    /class="combined-process-check"[\s\S]*?onchange="toggleCombinedProcessItems\(0, this\.checked\); expandCombinedProcess\(0\)"/,
  );
  assert.match(renderedHtml, /class="process-head combined-process-head"[\s\S]*?handleCombinedProcessHeaderClick\(event, 0\)/);
  assert.match(renderedHtml, /class="combined-process-toggle"/);
  assert.match(renderedHtml, /<input type="checkbox" class="combined-excel-required"\s+data-process-index="0">/);
  assert.doesNotMatch(renderedHtml, /class="combined-excel-required"[^>]*checked/);
  assert.match(renderedHtml, /Excel file required/);
  assert.match(renderedHtml, /class="combined-template-preview-button"[\s\S]*?Preview Template/);
  assert.match(renderedHtml, /<legend>Assigned Operators<\/legend>/);
  assert.match(renderedHtml, /class="combined-operator-check"/);
  assert.match(renderedHtml, /value="23"/);
  assert.match(renderedHtml, /value="24"/);
  assert.doesNotMatch(renderedHtml, /id="combinedOperator"/);
  assert.doesNotMatch(renderedHtml, /Show data/);
  const defaultDataRow = context.combinedDataRow({
    DataCode: "D1",
    DataName: "Data 1",
    SampleSize: "5 positions, 6 units/position, 30 units/wafer",
    LSL: "1",
    Target: "2",
    USL: "3",
  }, 0, 0);
  assert.match(
    defaultDataRow,
    /<textarea rows="1" class="combined-data-field" data-field="SampleSize" data-editable maxlength="200" title="5 positions, 6 units\/position, 30 units\/wafer"[^>]*readonly>5 positions, 6 units\/position, 30 units\/wafer<\/textarea>/,
  );
  assert.match(defaultDataRow, /data-field="LSL"[^>]*readonly>1<\/textarea>/);
  assert.match(defaultDataRow, /data-field="Target"[^>]*readonly>2<\/textarea>/);
  assert.match(defaultDataRow, /toggleCombinedDataEdit\(this\)">Edit/);
  assert.match(renderedHtml, /<col class="col-sample">/);
  assert.match(renderedHtml, /<th>Unit<\/th><th><\/th>/);

  const mockField = {
    value: "Top Side Chipping measurement",
    title: "",
    readOnly: true,
    dataset: {},
    style: {height: ""},
    scrollHeight: 42,
    offsetHeight: 34,
    clientHeight: 32,
  };
  context.resizeCombinedDataField(mockField);
  assert.equal(mockField.title, "Top Side Chipping measurement");
  assert.equal(mockField.style.height, "44px");

  const editButton = {
    textContent: "Edit",
    closest() {
      return {
        dataset: {custom: "false"},
        querySelectorAll() { return [mockField]; },
        querySelector() { return null; },
      };
    },
    after() {},
  };
  context.toggleCombinedDataEdit(editButton);
  assert.equal(mockField.readOnly, false);
  assert.equal(editButton.textContent, "Save");
  mockField.value = "Updated value";
  context.toggleCombinedDataEdit(editButton, "cancel");
  assert.equal(mockField.readOnly, true);
  assert.equal(mockField.value, "Top Side Chipping measurement");
  assert.equal(mockField.title, "Top Side Chipping measurement");
  assert.equal(editButton.textContent, "Edit");

  context.toggleCombinedProcessItems(0, true);
  assert.deepEqual(dataChecks.map(input => input.checked), [true, true]);
  assert.equal(processCheck.checked, true);
  context.expandCombinedProcess(0);
  assert.equal(processBody.classList.hidden, false);
  assert.equal(processToggle.attributes["aria-expanded"], "true");

  context.toggleCombinedProcessItems(0, false);
  assert.deepEqual(dataChecks.map(input => input.checked), [false, false]);
  assert.equal(processCheck.checked, false);

  context.previewCombinedProcessTemplate(0);
  assert.equal(previewInvocations.length, 1);
  assert.equal(previewInvocations[0].productCode, "PROD-1");
  assert.equal(previewInvocations[0].processCode, "P1");
  assert.equal(previewInvocations[0].draftItems.length, 0);

  context.toggleCombinedProcessItems(0, true);
  context.previewCombinedProcessTemplate(0);
  assert.equal(previewInvocations.length, 2);
  assert.deepEqual(
    Array.from(previewInvocations[1].draftItems, item => item.DataCode),
    ["D1", "D2"],
  );

  // Custom row Done preserves values, readonly layout sizing, and selection
  const customFields = [
    {
      value: "CUST-01",
      defaultValue: "",
      title: "",
      readOnly: false,
      dataset: {field: "DataCode"},
      style: {height: ""},
      scrollHeight: 36,
      offsetHeight: 34,
      clientHeight: 32,
      scrollTop: 5,
    },
    {
      value: "Custom Check",
      defaultValue: "",
      title: "",
      readOnly: false,
      dataset: {field: "DataName"},
      style: {height: ""},
      scrollHeight: 36,
      offsetHeight: 34,
      clientHeight: 32,
      scrollTop: 4,
    },
  ];
  const customRow = {
    dataset: {custom: "true", index: "-1"},
    querySelectorAll(sel) {
      return sel === "[data-editable]" || sel === "[data-field]" ? customFields : [];
    },
    querySelector() { return null; },
  };
  const customDoneButton = {
    textContent: "Done",
    closest(sel) { return sel === ".combined-data-row" ? customRow : null; },
    after() {},
  };
  context.toggleCombinedDataEdit(customDoneButton);
  assert.equal(customDoneButton.textContent, "Edit");
  assert.equal(customFields[0].readOnly, true);
  assert.equal(customFields[0].value, "CUST-01");
  assert.equal(customFields[0].defaultValue, "CUST-01");
  assert.equal(customFields[0].title, "CUST-01");
  assert.equal(customFields[0].scrollTop, 0);
  assert.equal(customFields[0].style.height, "38px");
  assert.equal(customFields[1].value, "Custom Check");

  context.toggleCombinedDataEdit(customDoneButton);
  assert.equal(customDoneButton.textContent, "Save");
  assert.equal(customFields[0].readOnly, false);
  customFields[0].value = "CUST-02";
  context.toggleCombinedDataEdit(customDoneButton);
  assert.equal(customDoneButton.textContent, "Edit");
  assert.equal(customFields[0].readOnly, true);
  assert.equal(customFields[0].value, "CUST-02");
  assert.equal(customFields[0].defaultValue, "CUST-02");

  // Process without data requirements stays selected when 0 items are checked
  context.productData.processes.push({
    ProcessCode: "P-EMPTY",
    ProcessName: "Visual Check",
    DataCollection: [],
  });
  const emptyProcessCheck = {checked: true};
  const origQuerySelector = context.document.querySelector;
  const origQuerySelectorAll = context.document.querySelectorAll;
  context.document.querySelector = sel => (
    sel === '.combined-process-check[data-process-index="1"]' ? emptyProcessCheck : origQuerySelector(sel)
  );
  context.document.querySelectorAll = sel => (
    sel === '.combined-item-check[data-process-index="1"]:checked' ? [] : origQuerySelectorAll(sel)
  );
  context.syncCombinedProcessSelection(1);
  assert.equal(emptyProcessCheck.checked, true);

  const excelRequiredMap = {"0": false, "1": true};
  context.document.querySelector = sel => {
    if (sel.startsWith(".combined-process-check[data-process-index=")) return {checked: true};
    const excelMatch = sel.match(/^\.combined-excel-required\[data-process-index="(\d+)"\]$/);
    if (excelMatch) return {checked: Boolean(excelRequiredMap[excelMatch[1]])};
    return origQuerySelector(sel);
  };
  context.productData.package = {PackageCode: "PKG"};
  const payload = context.collectCombinedRequestPayload();
  assert.equal(payload.processes[0].requiresExcel, false);
  assert.equal(payload.processes[1].requiresExcel, true);

  // "+ Add Process / Step" lives inside Create Request Step 1 (not in owner-workflow preview)
  const ownerWorkflowSource = fs.readFileSync("static/js/owner-workflow.js", "utf8");
  assert.doesNotMatch(ownerWorkflowSource, /openAddProcessDialog|\+ Add Process \/ Step/);

  const savedProcesses = context.productData.processes;
  context.role = "owner";
  context.productData.processes = [];
  await context.openCombinedRequestBuilder();
  assert.match(renderedHtml, /id="combinedWizardStep1"[\s\S]*openAddProcessFromCombinedWizard\(\)/);
  assert.match(renderedHtml, /\+ Add Process \/ Step/);
  assert.match(renderedHtml, /No processes configured for this Product yet\./);

  context.role = "operator";
  await context.openCombinedRequestBuilder();
  assert.doesNotMatch(renderedHtml, /openAddProcessFromCombinedWizard/);
  context.productData.processes = savedProcesses;

  console.log("Selecting a process selects all its data items and custom rows persist on Done.");
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
