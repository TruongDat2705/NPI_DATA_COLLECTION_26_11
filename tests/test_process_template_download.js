const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

async function main() {
  const navigations = [];
  const appended = [];
  const fetchCalls = [];
  let previewResponse = {
    status: "COMPLETED",
    productCode: "P1",
    processCode: "WAFER_SAW_WASH",
    requestId: "REQ-1",
    fileName: "Master_REQ-1.xlsx",
    downloadUrl: "/api/process-templates/P1/WAFER_SAW_WASH/download?requestId=REQ-1",
    imageBaseUrl: "/api/process-templates/P1/WAFER_SAW_WASH/preview/images",
    sheets: ["MEASUREMENT", "Images"],
    sheetName: "MEASUREMENT",
    startRow: 1,
    columnLabels: ["A", "B", "D"],
    rows: [["LOT_ID", "KERF", "CUSTOM_1"]],
    images: [],
    hiddenColumns: ["SIDEWALL"],
    headerComments: {1: "DataName: Kerf Width"},
  };
  function makeEl() {
    const listeners = {};
    const children = [];
    const el = {
      id: "",
      className: "",
      hidden: false,
      open: false,
      textContent: "",
      _innerHTML: "",
      dataset: {},
      selectors: {},
      set innerHTML(val) {
        this._innerHTML = String(val);
        this._tabButtons = [];
        for (const m of this._innerHTML.matchAll(/data-sheet-name="([^"]+)"/g)) {
          const btnListeners = {};
          this._tabButtons.push({
            dataset: {sheetName: m[1]},
            addEventListener(n, cb) { btnListeners[n] = cb; },
            click() { btnListeners.click?.(); },
          });
        }
      },
      get innerHTML() { return this._innerHTML; },
      addEventListener(n, cb) { listeners[n] = cb; },
      querySelector(sel) { return el.selectors[sel] || null; },
      querySelectorAll(sel) {
        if (sel === ".template-preview-sheet-tab") return el._tabButtons || [];
        return [];
      },
      showModal() { el.open = true; },
      close() { el.open = false; },
      appendChild(node) { children.push(node); },
    };
    return el;
  }
  const byId = {};
  const dialog = makeEl();
  dialog.selectors = {
    ".template-preview-close": makeEl(),
    ".template-preview-title": makeEl(),
    ".template-preview-subtitle": makeEl(),
    ".template-preview-download-button": makeEl(),
    ".template-preview-body": makeEl(),
  };
  const context = {
    window: {
      location: {
        assign(url) {
          navigations.push(url);
        },
        replace() {},
      },
    },
    fetch: async (url, options = {}) => {
      fetchCalls.push({url, options});
      return {ok: true, status: 200, json: async () => previewResponse};
    },
    document: {
      getElementById: id => byId[id] || null,
      createElement(tag) {
        if (tag === "dialog") return dialog;
        return makeEl();
      },
      body: {
        appendChild(el) {
          appended.push(el);
          if (el.id) byId[el.id] = el;
        },
      },
    },
  };
  vm.createContext(context);
  vm.runInContext(
    fs.readFileSync("static/js/template-download.js", "utf8"),
    context,
  );

  const event = {
    prevented: false,
    stopped: false,
    preventDefault() {
      this.prevented = true;
    },
    stopPropagation() {
      this.stopped = true;
    },
  };
  const downloadUrl = "/api/process-templates/P1/WAFER_SAW_WASH/download";

  assert.equal(
    await context.downloadProcessTemplate(downloadUrl, event),
    false,
  );
  assert.equal(event.prevented, true);
  assert.equal(event.stopped, true);
  assert.deepEqual(navigations, [downloadUrl]);

  await context.openProcessTemplatePreview({
    productCode: "P1",
    processCode: "WAFER_SAW_WASH",
    processName: "Wafer Saw Wash",
    requestId: "REQ-1",
  });
  assert.equal(dialog.open, true);
  assert.equal(fetchCalls[0].url, "/api/process-templates/P1/WAFER_SAW_WASH/preview?requestId=REQ-1");
  const bodyHtml = dialog.selectors[".template-preview-body"].innerHTML;
  assert.match(bodyHtml, /Hidden unselected columns \(1\): SIDEWALL/);
  assert.match(bodyHtml, /title="DataName: Kerf Width"/);
  assert.match(bodyHtml, /template-header-row/);
  assert.equal(dialog.selectors[".template-preview-download-button"].hidden, false);

  await context.openProcessTemplatePreview({
    productCode: "P1",
    processCode: "WAFER_SAW_WASH",
    draftItems: [{DataCode: "KERF"}],
  });
  assert.equal(fetchCalls[1].url, "/api/process-templates/preview-draft");
  assert.equal(fetchCalls[1].options.method, "POST");
}

main().then(
  () => console.log("Process template downloads navigate to the download endpoint."),
  error => {
    console.error(error);
    process.exitCode = 1;
  },
);
