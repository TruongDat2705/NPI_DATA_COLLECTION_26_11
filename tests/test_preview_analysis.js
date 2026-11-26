const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

const calls = [];
const previewContent = {innerHTML: ""};
const context = {
  window: {previewAnalysisSubmissionId: "SUB-1"},
  document: {
    getElementById(id) {
      return id === "previewAnalysisContent" ? previewContent : null;
    },
  },
  async fetchJson(url) {
    calls.push(url);
    return {sheets: []};
  },
  async openPreview(...args) {
    calls.push(args);
  },
  escapeHtml(value) {
    return String(value ?? "");
  },
};

vm.createContext(context);
vm.runInContext(fs.readFileSync("static/js/analysis.js", "utf8"), context);

(async () => {
  await context.analyzeSubmission("SUB-1");
  assert.deepEqual(calls[0], ["SUB-1", "", true]);

  await context.loadPreviewAnalysis("SUB-1");
  assert.equal(calls[1], "/api/submissions/SUB-1/analysis");
  assert.match(previewContent.innerHTML, /No Y-column parameters/);

  console.log("Data analysis opens and renders inside the Excel preview.");
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
