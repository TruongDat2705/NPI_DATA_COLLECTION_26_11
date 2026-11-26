const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

function templateControl(productCode, downloadUrl) {
  const status = {textContent: ""};
  const button = {disabled: true, dataset: {}};
  const previewButton = {disabled: true};
  return {
    dataset: {
      templateAvailability: `/api/process-templates/${productCode}/availability`,
      templateDownload: downloadUrl,
    },
    status,
    button,
    previewButton,
    querySelector(selector) {
      if (selector === ".process-template-download-status") return status;
      if (selector === ".process-template-download-button") return button;
      if (selector === ".process-template-preview-button") return previewButton;
      return null;
    },
  };
}

const available = templateControl("P1", "/download/P1");
const missing = templateControl("P2", "/download/P2");
const context = {
  E(value) { return String(value ?? ""); },
  document: {
    querySelectorAll() {
      return [available, missing];
    },
  },
  async fetchJson(url) {
    return url.includes("P1")
      ? {available: true, fileName: "P1_Master.xlsx"}
      : {available: false};
  },
};

vm.createContext(context);
vm.runInContext(
  fs.readFileSync("static/js/request-details.js", "utf8"),
  context,
);

const uploadMarkup = context.uploadArea("REQ-1", "", false, false, "");
assert.match(uploadMarkup, /<h3>Import File<\/h3>/);
assert.doesNotMatch(uploadMarkup, /Import Excel File/);

context.checkProcessTemplateAvailability().then(() => {
  assert.equal(available.button.disabled, false);
  assert.equal(available.previewButton.disabled, false);
  assert.equal(available.button.dataset.downloadUrl, "/download/P1");
  assert.match(available.status.textContent, /template is available.*P1_Master\.xlsx/);
  assert.equal(missing.button.disabled, true);
  assert.equal(missing.previewButton.disabled, true);
  assert.match(missing.status.textContent, /Ask an Administrator/);
  console.log("Request details explain process-template availability.");
}).catch(error => {
  console.error(error);
  process.exitCode = 1;
});
