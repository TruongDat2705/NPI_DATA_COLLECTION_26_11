const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

const elements = new Map();
const classList = () => ({
  values: new Set(["hide"]),
  add(value) { this.values.add(value); },
  remove(value) { this.values.delete(value); },
  contains(value) { return this.values.has(value); },
});
const search = {value: "B1T"};
const suggestions = {
  classList: classList(),
  children: [],
  innerHTML: "",
  appendChild(option) { this.children.push(option); },
};
elements.set("ownerSearch", search);
elements.set("ownerSuggestions", suggestions);

const context = {
  clearTimeout,
  document: {
    getElementById(id) { return elements.get(id) || null; },
    createElement() {
      return {
        addEventListener(event, callback) {
          this[event] = callback;
        },
      };
    },
  },
  async fetchJson(url) {
    if (url === "/api/admin/process-templates") {
      return {
        templates: [{
          productCode: "P1",
          processCode: "WASH",
          fileName: "Wash_Master.xlsx",
        }],
      };
    }
    assert.equal(url, "/api/requirement/products?q=B1T");
    return {
      products: [{
        productCode: "B1T_CO2_IGBT",
        productName: "B1T CO2 IGBT",
      }],
    };
  },
  E(value) { return String(value ?? ""); },
  setTimeout,
};

vm.createContext(context);
vm.runInContext(fs.readFileSync("static/js/requirements.js", "utf8"), context);
vm.runInContext(fs.readFileSync("static/js/owner-workflow.js", "utf8"), context);

(async () => {
  let selected = false;
  context.ownerProductSearch = () => { selected = true; };
  await context.loadOwnerProductSuggestions("B1T");
  await new Promise(resolve => setTimeout(resolve, 180));

  assert.equal(suggestions.children.length, 1);
  assert.equal(
    suggestions.children[0].textContent,
    "B1T_CO2_IGBT - B1T CO2 IGBT"
  );
  assert.equal(suggestions.classList.contains("hide"), false);

  suggestions.children[0].mousedown({preventDefault() {}});
  assert.equal(search.value, "B1T_CO2_IGBT");
  assert.equal(suggestions.classList.contains("hide"), true);
  assert.equal(selected, true);

  const disabledDownloadHtml = context.processTemplateDownload("P1", "WASH");
  assert.match(disabledDownloadHtml, /class="primary process-template-download-trigger"/);
  assert.match(disabledDownloadHtml, /\bdisabled\b/);
  assert.doesNotMatch(disabledDownloadHtml, /<a\b/);

  const actionWash = {
    dataset: {templateProduct: "P1", templateProcess: "WASH"},
    button: {disabled: true, title: ""},
    status: {textContent: ""},
    querySelector(sel) {
      if (sel === ".process-template-download-trigger") return this.button;
      if (sel === ".process-template-action-status") return this.status;
      return null;
    },
  };
  const actionMissing = {
    dataset: {templateProduct: "P1", templateProcess: "MISSING_PROC"},
    button: {disabled: true, title: ""},
    status: {textContent: ""},
    querySelector(sel) {
      if (sel === ".process-template-download-trigger") return this.button;
      if (sel === ".process-template-action-status") return this.status;
      return null;
    },
  };
  await context.syncOwnerProcessTemplateDownloads({
    querySelectorAll(sel) {
      return sel === ".process-template-action" ? [actionWash, actionMissing] : [];
    },
  }, "P1");
  assert.equal(actionWash.button.disabled, false);
  assert.equal(actionWash.button.title, "Wash_Master.xlsx");
  assert.equal(actionWash.status.textContent, "");
  assert.equal(actionMissing.button.disabled, true);
  assert.equal(actionMissing.status.textContent, "No template uploaded");

  console.log("Create Request product suggestions select and load the product.");
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
