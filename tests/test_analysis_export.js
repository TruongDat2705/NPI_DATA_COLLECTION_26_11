const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

let createdLink;
let csvBlob;
const context = {
  Blob,
  URL: {
    createObjectURL(blob) {
      csvBlob = blob;
      return "blob:test";
    },
    revokeObjectURL() {},
  },
  document: {
    getElementById(id) {
      return id === "analysisParameter" ? {value: "0"} : null;
    },
    createElement() {
      createdLink = {
        click() {},
        remove() {},
      };
      return createdLink;
    },
    body: {appendChild() {}},
  },
  alert(message) {
    throw new Error(message);
  },
};
vm.createContext(context);
vm.runInContext(
  fs.readFileSync("static/js/analysis.js", "utf8"),
  context,
);
context.currentAnalysisData = {
  requestId: "REQ-123",
  submissionId: "SUB-456",
  submission: {
    version: 2,
    fileName: "measurements.xlsx",
    uploadedBy: "Operator",
    uploadedAt: "2026-10-20T10:00:00Z",
  },
  sheets: [{
    name: "Measurements",
    columns: [{
      header: "RESULT",
      dataCode: "RESULT",
      dataName: "Result",
      unit: "mm",
      lsl: 1,
      target: 2,
      usl: 3,
      values: [1.5, 2.5],
      xAxes: [{column: "LOT_ID", level: 1}],
      xHierarchyValues: [["LOT-1"], ["=HYPERLINK(\"bad\")"]],
    }],
  }],
};
context.currentQcTool = "histogram";
context.exportAnalysisCsv();

csvBlob.text().then(csv => {
  assert.match(csv, /REQ-123/);
  assert.match(csv, /measurements\.xlsx/);
  assert.match(csv, /QC Tool/);
  assert.match(csv, /histogram/);
  assert.match(csv, /Cp/);
  assert.match(csv, /"'\=HYPERLINK/);
  assert.equal(createdLink.download, "REQ-123-v2-RESULT.csv");
  console.log("Analysis CSV export includes traceability and escapes formula-like labels.");
}).catch(error => {
  console.error(error);
  process.exitCode = 1;
});
