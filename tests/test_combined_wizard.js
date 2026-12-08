const fs = require("node:fs");
const vm = require("node:vm");
const test = require("node:test");
const assert = require("node:assert/strict");
const context = {};
vm.createContext(context);
vm.runInContext(fs.readFileSync("static/js/combined-requests.js", "utf8"), context);
vm.runInContext(fs.readFileSync("static/js/combined-request-wizard.js", "utf8"), context);
test("wizard step 1 (Processes & data) rejects empty selection and incomplete item rows", () => {
  assert.match(context.combinedWizardError(1, {processes: []}), /process/i);
  assert.match(context.combinedWizardError(1, {processes: [{items: []}]}), /item/i);
  assert.equal(context.combinedWizardError(1, {processes: [{hasDataRequirements: false, items: []}]}), "");
  assert.match(context.combinedWizardError(1, {processes: [{items: [{DataCode: " ", DataName: "Length"}]}]}), /Data Code/i);
  assert.equal(context.combinedWizardError(1, {processes: [{items: [{DataCode: "L1", DataName: "Length"}]}]}), "");
});
test("wizard step 2 (Request details) requires assigned operators and a valid build/priority", () => {
  assert.match(context.combinedWizardError(2, {assignedOperatorUserIds: [], build: "", priority: ""}), /operator/i);
  assert.match(context.combinedWizardError(2, {assignedOperatorUserIds: [8], build: "", priority: "High"}), /build/i);
  assert.equal(context.combinedWizardError(2, {assignedOperatorUserIds: [8], build: "Qual", priority: "High"}), "");
  assert.match(
    context.combinedWizardError(2, {
      assignedOperatorUserIds: [8],
      build: "Qual",
      priority: "High",
      customFieldDefs: [{code: "wafer_id", label: "Wafer ID", required: true}],
      extraFields: {},
    }),
    /Wafer ID/,
  );
  assert.equal(
    context.combinedWizardError(2, {
      assignedOperatorUserIds: [8],
      build: "Qual",
      priority: "High",
      customFieldDefs: [{code: "wafer_id", label: "Wafer ID", required: true}],
      extraFields: {wafer_id: "W-12"},
    }),
    "",
  );
});
test("final confirmation does not bypass either validation stage", () => {
  assert.match(context.combinedWizardError(3, {assignedOperatorUserIds: [], processes: []}), /process/i);
  assert.match(context.combinedWizardError(3, {assignedOperatorUserIds: [], processes: [{items: [{DataCode: "L1", DataName: "Length"}]}]}), /operator/i);
});
