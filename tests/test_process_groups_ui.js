const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const test = require("node:test");

const requirementsSource = fs.readFileSync("static/js/requirements.js", "utf8");

function loadRequirementsContext() {
  const context = {
    E(value) {
      return String(value ?? "");
    },
    escapeHtml(value) {
      return String(value ?? "");
    },
    role: "owner",
    document: {
      getElementById() { return null; },
      querySelector() { return null; },
      querySelectorAll() { return []; },
    },
  };
  vm.createContext(context);
  vm.runInContext(requirementsSource, context);
  return context;
}

test("parseImportedProcessGroupsPayload validates and normalizes group JSON", () => {
  const ctx = loadRequirementsContext();

  const fromWrapper = ctx.parseImportedProcessGroupsPayload(JSON.stringify({
    version: 1,
    groups: [
      {
        groupCode: " wafer_saw_wash_group ",
        groupName: "Wafer Saw Wash",
        processCodes: ["wafer_saw_wash", "WAFER_SAW_WASH", "die_saw"],
        rules: {
          extraRequestFields: ["laserscribe"],
          templateProfiles: ["chipping_standard"],
          parserType: "chipping_fixed_form",
          highlightTopBackMax: true,
        },
      },
      {
        groupCode: "default",
        groupName: "Default",
        processCodes: ["IGNORED"],
      },
    ],
  }));
  assert.equal(fromWrapper.length, 2);
  assert.equal(fromWrapper[0].groupCode, "WAFER_SAW_WASH_GROUP");
  assert.deepEqual([...fromWrapper[0].processCodes], ["WAFER_SAW_WASH", "DIE_SAW"]);
  assert.deepEqual([...fromWrapper[0].rules.templateProfiles], ["CHIPPING_STANDARD"]);
  assert.equal(fromWrapper[0].rules.parserType, "CHIPPING_FIXED_FORM");
  assert.equal(fromWrapper[0].rules.highlightTopBackMax, true);
  assert.equal(fromWrapper[1].isDefault, true);
  assert.deepEqual([...fromWrapper[1].processCodes], []);

  const fromArray = ctx.parseImportedProcessGroupsPayload(JSON.stringify([
    {groupCode: "DEFAULT", groupName: "Default Process Group"},
  ]));
  assert.equal(fromArray.length, 1);

  assert.throws(() => ctx.parseImportedProcessGroupsPayload(""), /empty/i);
  assert.throws(() => ctx.parseImportedProcessGroupsPayload("{bad json"), /Invalid JSON/i);
  assert.throws(() => ctx.parseImportedProcessGroupsPayload("{\"groups\": []}"), /non-empty/i);
  assert.throws(() => ctx.parseImportedProcessGroupsPayload("[{\"groupName\": \"No Code\"}]"), /groupCode/i);
  assert.throws(() => ctx.parseImportedProcessGroupsPayload("[{\"groupCode\": \"G1\"}]"), /groupName/i);
});

test("Manage Process Groups modal includes searchable checkbox picker and JSON import/export", () => {
  assert.match(requirementsSource, /class="process-group-filter"/);
  assert.match(requirementsSource, /class="process-group-checkbox-grid"/);
  assert.match(requirementsSource, /data-group-process="\$\{E\(procCode\)\}"/);
  assert.match(requirementsSource, /id="exportProcessGroupsBtn"/);
  assert.match(requirementsSource, /id="importProcessGroupsBtn"/);
  assert.match(requirementsSource, /id="importProcessGroupsFile"/);
});
