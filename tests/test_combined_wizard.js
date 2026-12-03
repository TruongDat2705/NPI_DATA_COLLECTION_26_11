const fs = require("node:fs");
const vm = require("node:vm");
const test = require("node:test");
const assert = require("node:assert/strict");
const context = {};
vm.createContext(context);
vm.runInContext(fs.readFileSync("static/js/combined-requests.js", "utf8"), context);
vm.runInContext(fs.readFileSync("static/js/combined-request-wizard.js", "utf8"), context);
test("wizard metadata requires assigned operators and a valid build/priority", () => {
  assert.match(context.combinedWizardError(1, {assignedOperatorUserIds: [], build: "", priority: ""}), /operator/i);
  assert.match(context.combinedWizardError(1, {assignedOperatorUserIds: [8], build: "", priority: "High"}), /build/i);
  assert.equal(context.combinedWizardError(1, {assignedOperatorUserIds: [8], build: "Qual", priority: "High"}), "");
});
test("wizard process step rejects empty selection and incomplete item rows", () => {
  assert.match(context.combinedWizardError(2, {processes: []}), /process/i);
  assert.match(context.combinedWizardError(2, {processes: [{items: []}]}), /item/i);
  assert.equal(context.combinedWizardError(2, {processes: [{hasDataRequirements: false, items: []}]}), "");
  assert.match(context.combinedWizardError(2, {processes: [{items: [{DataCode: " ", DataName: "Length"}]}]}), /Data Code/i);
  assert.equal(context.combinedWizardError(2, {processes: [{items: [{DataCode: "L1", DataName: "Length"}]}]}), "");
});
test("final confirmation does not bypass either validation stage", () => {
  assert.match(context.combinedWizardError(3, {assignedOperatorUserIds: [], processes: []}), /operator/i);
});
