const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

function makeClassList(initial = []) {
  const set = new Set(initial);
  return {
    add: (...names) => names.forEach(name => set.add(name)),
    remove: (...names) => names.forEach(name => set.delete(name)),
    contains: name => set.has(name),
    toggle: (name, force) => {
      const next = force === undefined ? !set.has(name) : Boolean(force);
      if (next) set.add(name);
      else set.delete(name);
      return next;
    },
  };
}

function makeStubElement(selectors = {}) {
  const listeners = {};
  return {
    hidden: false,
    disabled: false,
    textContent: "",
    innerHTML: "",
    value: "",
    className: "",
    files: [],
    dataset: {},
    classList: makeClassList(),
    addEventListener(name, cb) { listeners[name] = cb; },
    dispatch(name, event = {}) { return listeners[name]?.(event); },
    querySelector(sel) { return selectors[sel] || null; },
    showModal() { this.open = true; },
    close() { this.open = false; },
  };
}

let serverDocuments = [
  {
    documentId: "aaaaaaaa1111",
    fileName: "Initial_<xss>.pdf",
    fileSize: 2048,
    uploadedBy: "Owner One",
    uploadedAtUtc: "2026-11-20T03:00:00Z",
    downloadUrl: "/api/process-documents/P1/WASH/aaaaaaaa1111/download",
  },
];
const fetchCalls = [];
let confirmCalls = 0;

const dialogElements = {
  ".process-documents-title": makeStubElement(),
  ".process-documents-subtitle": makeStubElement(),
  ".process-documents-upload": makeStubElement(),
  ".process-documents-file": makeStubElement(),
  ".process-documents-upload-button": makeStubElement(),
  ".process-documents-feedback": makeStubElement(),
  ".process-documents-list-heading": makeStubElement(),
  ".process-documents-list": makeStubElement(),
  ".process-documents-close": makeStubElement(),
};
const dialog = makeStubElement(dialogElements);

const rowElements = {
  ".process-document-open": makeStubElement(),
  ".process-document-count": makeStubElement(),
  ".process-document-status": makeStubElement(),
};
const actionsRow = {
  dataset: {productCode: "P1", processCode: "WASH", processName: "Wafer Saw Wash"},
  querySelector: sel => rowElements[sel] || null,
};

const templateElements = {
  ".process-template-file": makeStubElement(),
  ".process-template-upload-button": makeStubElement(),
  ".process-template-upload-status": makeStubElement(),
  ".process-template-current-status": makeStubElement(),
  ".process-template-preview-button": makeStubElement(),
  ".process-template-download-button": makeStubElement(),
  ".process-template-delete-button": makeStubElement(),
};
const templateUploadRow = {
  dataset: {productCode: "P1", processCode: "WASH", processName: "Wafer Saw Wash"},
  querySelector: sel => templateElements[sel] || null,
};

const previewCalls = [];
let templateAvailable = true;

const byId = {};
const context = {
  currentUser: {role: "OWNER"},
  FormData: class {
    constructor() { this.entries = []; }
    append(key, value) { this.entries.push([key, value]); }
  },
  confirm() {
    confirmCalls += 1;
    return true;
  },
  openProcessTemplatePreview(options) {
    previewCalls.push(options);
  },
  downloadProcessTemplate() {},
  escapeHtml(value) {
    return String(value ?? "").replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;").replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;").replaceAll("'", "&#39;");
  },
  document: {
    getElementById: id => byId[id] || null,
    createElement(tag) {
      if (tag === "dialog") {
        dialog.id = "processDocumentsDialog";
        return dialog;
      }
      return makeStubElement();
    },
    body: {
      appendChild(el) {
        if (el.id) byId[el.id] = el;
      },
    },
  },
  async fetchJson(url, options = {}) {
    fetchCalls.push({url, method: options.method || "GET", body: options.body});
    if (url.includes("/api/process-templates/") && url.endsWith("/availability")) {
      return {status: "COMPLETED", available: templateAvailable, fileName: "Master.xlsx", uploadedBy: "Owner One"};
    }
    if ((options.method || "GET") === "DELETE" && url.includes("/api/admin/process-templates/")) {
      templateAvailable = false;
      return {status: "COMPLETED", message: "Deleted"};
    }
    if ((options.method || "GET") === "POST") {
      const file = options.body.entries[0][1];
      const newDoc = {
        documentId: `bbbbbbbb000${serverDocuments.length + 1}`,
        fileName: file.name,
        fileSize: 4096,
        uploadedBy: "Owner One",
        uploadedAtUtc: "2026-11-20T03:05:00Z",
        downloadUrl: `/api/process-documents/P1/WASH/bbbbbbbb000${serverDocuments.length + 1}/download`,
      };
      serverDocuments = [...serverDocuments, newDoc];
      return {status: "COMPLETED", count: serverDocuments.length, documents: serverDocuments};
    }
    if (options.method === "DELETE") {
      const docId = url.split("/").pop();
      serverDocuments = serverDocuments.filter(doc => doc.documentId !== docId);
      return {status: "COMPLETED", count: serverDocuments.length, documents: serverDocuments};
    }
    return {
      status: "COMPLETED",
      available: serverDocuments.length > 0,
      count: serverDocuments.length,
      documents: serverDocuments,
    };
  },
};
vm.createContext(context);
vm.runInContext(
  fs.readFileSync("static/js/requirements.js", "utf8"),
  context,
);

(async () => {
  // 1. Role-specific markup uses Process Documents popup + Process Template controls
  const ownerActions = context.processDocumentActions("P1", "WASH", "Wafer Saw Wash");
  assert.match(ownerActions, /process-document-open/);
  assert.match(ownerActions, /Process Documents/);
  assert.doesNotMatch(ownerActions, /class="process-document-file"/);
  assert.match(ownerActions, /Upload Process Template/);
  assert.match(ownerActions, /process-template-preview-button/);
  assert.match(ownerActions, /process-template-delete-button/);

  const requirementHtml = context.processRequirement([{
    ProcessName: "Wafer Saw Wash",
    ProcessCode: "WASH",
    DataCollection: [],
  }], "P1");
  assert.doesNotMatch(requirementHtml, /Download Excel Template/);
  assert.match(requirementHtml, /Process Documents/);

  context.currentUser = {role: "OPERATOR"};
  const operatorActions = context.processDocumentActions("P1", "WASH", "Wafer Saw Wash");
  assert.match(operatorActions, /process-document-open/);
  assert.doesNotMatch(operatorActions, /type="file"/);

  context.currentUser = {role: "ADMIN"};
  const adminActions = context.processDocumentActions("P1", "WASH", "Wafer Saw Wash");
  assert.doesNotMatch(adminActions, /process-document-open/);
  assert.match(adminActions, /Upload Process Template/);
  assert.match(adminActions, /process-template-preview-button/);
  assert.match(adminActions, /process-template-delete-button/);

  // 2. Owner initializes row, opens popup, uploads 2 files sequentially, and deletes 1
  context.currentUser = {role: "OWNER"};
  context.initializeProcessDocumentActions({
    querySelectorAll: sel => {
      if (sel === "[data-process-document]") return [actionsRow];
      if (sel === ".process-template-upload") return [templateUploadRow];
      return [];
    },
  });
  await new Promise(resolve => setTimeout(resolve, 0));

  assert.equal(templateElements[".process-template-preview-button"].disabled, false);
  assert.equal(templateElements[".process-template-delete-button"].disabled, false);
  assert.match(templateElements[".process-template-current-status"].textContent, /Master\.xlsx/);
  templateElements[".process-template-preview-button"].dispatch("click");
  assert.equal(previewCalls.length, 1);
  assert.equal(previewCalls[0].processCode, "WASH");

  await templateElements[".process-template-delete-button"].dispatch("click");
  assert.equal(confirmCalls, 1);
  assert.equal(templateElements[".process-template-preview-button"].disabled, true);
  assert.equal(templateElements[".process-template-delete-button"].disabled, true);
  assert.match(templateElements[".process-template-current-status"].textContent, /No template uploaded/);

  assert.equal(rowElements[".process-document-count"].textContent, "1");
  assert.equal(rowElements[".process-document-count"].hidden, false);
  assert.equal(rowElements[".process-document-status"].textContent, "1 document(s) attached");

  rowElements[".process-document-open"].dispatch("click");
  await new Promise(resolve => setTimeout(resolve, 0));

  assert.equal(dialog.open, true);
  assert.equal(dialogElements[".process-documents-upload"].hidden, false);
  assert.match(dialogElements[".process-documents-list"].innerHTML, /Initial_&lt;xss&gt;\.pdf/);
  assert.doesNotMatch(dialogElements[".process-documents-list"].innerHTML, /<xss>/);
  assert.match(dialogElements[".process-documents-list"].innerHTML, /process-document-item-delete/);

  // Sequential multi-file upload
  dialogElements[".process-documents-file"].files = [{name: "Step1.pptx"}, {name: "Step2.pdf"}];
  await dialogElements[".process-documents-upload-button"].dispatch("click");
  const postCalls = fetchCalls.filter(call => call.method === "POST");
  assert.equal(postCalls.length, 2);
  assert.equal(rowElements[".process-document-count"].textContent, "3");
  assert.equal(rowElements[".process-document-status"].textContent, "3 document(s) attached");
  assert.match(dialogElements[".process-documents-list-heading"].textContent, /\(3\)/);
  assert.match(dialogElements[".process-documents-list"].innerHTML, /Step1\.pptx/);
  assert.match(dialogElements[".process-documents-list"].innerHTML, /Step2\.pdf/);

  // Delete one document
  const deleteBtn = makeStubElement();
  deleteBtn.dataset = {documentId: "aaaaaaaa1111", fileName: "Initial_<xss>.pdf"};
  await dialogElements[".process-documents-list"].dispatch("click", {
    target: {closest: sel => (sel === ".process-document-item-delete" ? deleteBtn : null)},
  });
  assert.equal(confirmCalls, 2);
  assert.equal(rowElements[".process-document-count"].textContent, "2");
  assert.doesNotMatch(dialogElements[".process-documents-list"].innerHTML, /Initial_/);

  // 3. Operator popup is read-only (no upload, no delete)
  context.currentUser = {role: "OPERATOR"};
  rowElements[".process-document-open"].dispatch("click");
  await new Promise(resolve => setTimeout(resolve, 0));
  assert.equal(dialogElements[".process-documents-upload"].hidden, true);
  assert.doesNotMatch(dialogElements[".process-documents-list"].innerHTML, /process-document-item-delete/);
  assert.match(dialogElements[".process-documents-list"].innerHTML, /Step1\.pptx/);

  console.log("Process Document actions and popup multi-file workflow passed.");
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
