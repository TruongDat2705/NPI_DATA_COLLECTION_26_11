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

// 1. Multi-file submission list renders multiple entries, escaping names & offering Remove before submit
{
  const context = {
    document: {addEventListener() {}},
    window: {},
    previewReturnHtml: null,
    currentSubmission: null,
    selection: null,
    loadCurrentUser() {},
    E: escapeHtml,
    J: value => escapeHtml(JSON.stringify(value ?? "")),
  };
  vm.createContext(context);
  vm.runInContext(fs.readFileSync("static/js/submissions.js", "utf8"), context);

  const html = context.submissionFileListMarkup(
    [
      {submission_id: "SUB-1", original_name: "form_<script>.xlsx", version: 1, status: "UPLOADED"},
      {submission_id: "SUB-2", original_name: "notes.pdf", version: 2, status: "UPLOADED"},
    ],
    "REQ-1",
    "uploadResult",
    false,
    true,
  );
  assert.doesNotMatch(html, /<script>/);
  assert.match(html, /form_&lt;script&gt;\.xlsx/);
  assert.equal((html.match(/>Preview<\/button>/g) || []).length, 2);
  assert.equal((html.match(/>Download<\/button>/g) || []).length, 2);
  assert.match(html, /removePendingSubmission/);
}

// 2. Template inspection dialog renders metadata, tables, formula count, and X/Y/FORMULA/IGNORE selectors safely
(async () => {
  let bodyEl = {innerHTML: "", querySelectorAll() { return []; }, querySelector() { return null; }};
  const saveBtn = {disabled: false, onclick: null};
  const dialog = {
    id: "templateInspectionDialog",
    open: false,
    showModal() { this.open = true; },
    close() { this.open = false; },
    addEventListener() {},
    querySelector(sel) {
      if (sel === ".template-inspection-body") return bodyEl;
      if (sel === ".template-inspection-save-button") return saveBtn;
      if (sel === ".template-inspection-title") return {textContent: ""};
      if (sel === ".template-inspection-subtitle") return {textContent: ""};
      return null;
    },
  };
  const context = {
    document: {
      getElementById(id) {
        return id === "templateInspectionDialog" ? dialog : null;
      },
      createElement() { return dialog; },
      body: {appendChild() {}},
    },
    E: escapeHtml,
    async fetchJson() {
      return {
        template: {
          templateId: "TPL-ABCD",
          templateName: "Chipping <Test>",
          fileName: "chipping.xlsx",
          inspection: {
            summary: {metadataCount: 1, dataTableCount: 1, formulaTableCount: 1, xColumnCount: 1, yColumnCount: 1},
            sheets: [{
              sheetName: "Sheet1",
              sheetType: "data_sheet",
              metadata: [{key: "Lot <b>ID</b>", cell: "R35", valueCell: "S35", formulaCell: "", hasFormula: false}],
              tables: [{
                tableId: "TBL-1",
                title: "Top Side",
                range: "E1:G33",
                tableType: "data_table",
                dataRowCount: 30,
                formulaCount: 0,
                columns: [
                  {column: "E", label: "No.", axis: "X", formulaCount: 0},
                  {column: "F", label: "Thickness", axis: "Y", formulaCount: 0},
                ],
              }],
              formulaTables: [{
                tableId: "TBL-2",
                title: "Summary",
                range: "E35:G39",
                tableType: "formula_table",
                dataRowCount: 5,
                formulaCount: 10,
                sampleFormulas: ["F35: =MIN(F4:F33)"],
                columns: [],
              }],
            }],
          },
        },
      };
    },
  };
  vm.createContext(context);
  vm.runInContext(fs.readFileSync("static/js/template-download.js", "utf8"), context);

  await context.openTemplateInspectionDialog({
    productCode: "APM16",
    processCode: "WAFER_SAW_WASH",
    templateId: "TPL-ABCD",
  });
  assert.doesNotMatch(bodyEl.innerHTML, /<b>ID<\/b>/);
  assert.match(bodyEl.innerHTML, /Lot &lt;b&gt;ID&lt;\/b&gt;/);
  assert.match(bodyEl.innerHTML, /Summary/);
  assert.match(bodyEl.innerHTML, /F35: =MIN\(F4:F33\)/);
  assert.equal(saveBtn.disabled, false);
  console.log("Multi-template and multi-file UI tests passed.");
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
