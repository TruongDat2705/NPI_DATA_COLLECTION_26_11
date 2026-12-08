const assert = require("node:assert/strict");
const fs = require("node:fs");
const test = require("node:test");
const vm = require("node:vm");

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

function serializeAttr(value) {
  return escapeHtml(JSON.stringify(value ?? ""));
}

test("submitCombinedRequest forwards templateIds to POST /api/request-groups", async () => {
  const requests = [];
  const messageEl = {className: "", textContent: "", innerHTML: ""};
  const context = {
    role: "owner",
    activeOperators: [{user_id: 21, display_name: "Operator One", username: "op1"}],
    productData: {
      package: {PackageCode: "PKG-1"},
      product: {ProductCode: "PRD-1", ProductName: "Product Alpha"},
      processes: [{
        ProcessCode: "WAFER_SAW",
        ProcessName: "Wafer Saw",
        DataCollection: [{DataCode: "KERF", DataName: "Kerf Width"}],
      }],
    },
    workspaceListSequence: 0,
    requestDetailSequence: 0,
    navigationState: {source: "request-list", listStatus: ""},
    requestHistoryFilters: {},
    window: {},
    previewReturnHtml: null,
    currentSubmission: null,
    selection: null,
    loadCurrentUser() {},
    E: escapeHtml,
    J: serializeAttr,
    alert() {},
    document: {
      getElementById(id) {
        if (id === "combinedBuild") return {value: "Qual"};
        if (id === "combinedPriority") return {value: "High"};
        if (id === "combinedGroupName") return {value: "Test Req"};
        if (id === "combinedLot") return {value: "LOT-1"};
        if (id === "combinedQty") return {value: "5"};
        if (id === "combinedDate") return {value: "2026-12-30"};
        if (id === "combinedNote") return {value: ""};
        if (id === "combinedRequestMessage") return messageEl;
        return null;
      },
      querySelector() { return null; },
      querySelectorAll(selector) {
        if (selector === ".combined-operator-check:checked") return [{value: "21"}];
        if (selector === '.combined-process-check[data-process-index="0"]') return [{checked: true}];
        if (selector === '.combined-item-check[data-process-index="0"]:checked') {
          return [{
            closest() {
              return {
                dataset: {custom: "false", index: "0"},
                querySelectorAll() { return []; },
              };
            },
          }];
        }
        if (selector === '.combined-template-check[data-process-index="0"]:checked') {
          return [
            {value: "TPL-1", dataset: {kind: "uploaded", label: "Form One"}},
            {value: "TPL-2", dataset: {kind: "uploaded", label: "Form Two"}},
          ];
        }
        return [];
      },
      createElement() {
        return {
          className: "",
          append() {},
          addEventListener() {},
          showModal() {},
          remove() {},
          close() {},
        };
      },
      body: {appendChild() {}},
    },
    async fetchJson(url, opts) {
      requests.push({url, opts});
      return {groupId: "REQ-MULTI"};
    },
  };
  vm.createContext(context);
  vm.runInContext(fs.readFileSync("static/js/combined-request-wizard.js", "utf8"), context);
  vm.runInContext(fs.readFileSync("static/js/combined-requests.js", "utf8"), context);
  context.combinedWizardError = () => "";
  context.showRequestCreatedDialog = () => {};

  const origDocQuerySelector = context.document.querySelector;
  context.document.querySelector = sel => {
    if (sel === '.combined-process-check[data-process-index="0"]') return {checked: true};
    if (sel === '.combined-excel-required[data-process-index="0"]') return {checked: true};
    return origDocQuerySelector(sel);
  };

  await context.submitCombinedRequest();
  assert.equal(requests.length, 1);
  assert.equal(requests[0].url, "/api/request-groups");
  const body = JSON.parse(requests[0].opts.body);
  assert.deepEqual([...body.processes[0].templateIds], ["TPL-1", "TPL-2"]);
});

test("openRequestGroup displays product name and Owner template management controls", async () => {
  const workEl = {innerHTML: "", isConnected: true};
  const context = {
    role: "owner",
    productData: null,
    workspaceListSequence: 0,
    requestDetailSequence: 0,
    navigationState: {source: "request-list", listStatus: ""},
    requestHistoryFilters: {},
    window: {},
    previewReturnHtml: null,
    currentSubmission: null,
    selection: null,
    loadCurrentUser() {},
    E: escapeHtml,
    J: serializeAttr,
    workflowStatusLabel: s => s,
    workflowNextStep: () => "Waiting",
    formatSubmissionTimestamp: v => v || "-",
    submissionActionsId: rid => `submission-actions-${rid}`,
    submissionActionButtons: sid => `<button>${sid}</button>`,
    dataTable: () => "<table></table>",
    checkProcessTemplateAvailability() {},
    document: {
      addEventListener() {},
      getElementById(id) {
        return id === "work" ? workEl : null;
      },
      querySelectorAll() { return []; },
    },
    async fetchJson() {
      return {
        group_id: "REQ-20261208-AAA",
        group_name: "Demo",
        product_code: "PRD-1",
        product_name: "Product Alpha",
        status: "PENDING_REQUEST",
        assigned_operators: "dat op",
        build: "Qual",
        priority: "High",
        lot_id: "LOT-1",
        quantity: "5",
        due_date: "2026-12-12",
        is_single_request: false,
        timeline: [],
        processes: [{
          process_order: 1,
          process_code: "WAFER_SAW",
          process_name: "Wafer Saw",
          request_id: "REQ-CHILD-1",
          status: "PENDING_REQUEST",
          requires_excel: true,
          items: [],
          selected_templates: [{
            id: "TPL-1",
            label: "Chipping Form",
            fileName: "chipping.xlsx",
            kind: "uploaded",
            downloadUrl: "/api/process-templates/PRD-1/WAFER_SAW/download?templateId=TPL-1",
          }],
          submissions: [{
            submission_id: "SUB-1",
            original_name: "filled_copy.xlsx",
            status: "UPLOADED",
            version: 1,
            matched_template: {
              matched: true,
              templateId: "TPL-1",
              templateName: "Chipping Form",
              method: "stamp",
              confidence: 1.0,
            },
          }],
        }],
      };
    },
  };
  vm.createContext(context);
  vm.runInContext(fs.readFileSync("static/js/request-details.js", "utf8"), context);
  vm.runInContext(fs.readFileSync("static/js/submissions.js", "utf8"), context);
  vm.runInContext(fs.readFileSync("static/js/combined-requests.js", "utf8"), context);

  await context.openRequestGroup("REQ-20261208-AAA");
  assert.match(workEl.innerHTML, /Product: <b>Product Alpha \(PRD-1\)<\/b>/);
  assert.match(workEl.innerHTML, /Manage Templates/);
  assert.match(workEl.innerHTML, /id="templateEditor-REQ-CHILD-1"/);
  assert.match(workEl.innerHTML, /Process Templates \(1\)/);
  assert.match(workEl.innerHTML, /Received/);
});

test("submissionFileListMarkup renders template match badges and escapes XSS", () => {
  const context = {
    document: {addEventListener() {}},
    window: {},
    previewReturnHtml: null,
    currentSubmission: null,
    selection: null,
    loadCurrentUser() {},
    E: escapeHtml,
    J: serializeAttr,
  };
  vm.createContext(context);
  vm.runInContext(fs.readFileSync("static/js/submissions.js", "utf8"), context);

  const html = context.submissionFileListMarkup(
    [
      {
        submission_id: "SUB-1",
        original_name: "a.xlsx",
        version: 1,
        status: "UPLOADED",
        matched_template: {matched: true, templateId: "T1", templateName: "<img onerror=alert(1)>", method: "stamp", confidence: 1.0},
      },
      {
        submission_id: "SUB-2",
        original_name: "b.xlsx",
        version: 2,
        status: "UPLOADED",
        matched_template: {matched: true, templateId: "T2", templateName: "Peeling Form", method: "structure", confidence: 0.87},
      },
      {
        submission_id: "SUB-3",
        original_name: "c.xlsx",
        version: 3,
        status: "UPLOADED",
        matched_template: {matched: false, method: "unmatched", confidence: 0.2},
      },
    ],
    "REQ-1",
    "uploadResult",
    false,
    false,
  );
  assert.match(html, /template-match-exact/);
  assert.match(html, /&lt;img onerror=alert\(1\)&gt;/);
  assert.doesNotMatch(html, /<img/);
  assert.match(html, /template-match-auto/);
  assert.match(html, /Peeling Form \(87%\)/);
  assert.match(html, /template-match-unmatched/);
  assert.match(html, /Template: Unmatched/);
});

test("sequential uploads (#1 -> #2 -> #3) and delete keep submission actions list outside uploadResult", async () => {
  const byId = new Map();
  function makeNode(id) {
    return {
      id,
      className: "",
      _innerHTML: "",
      children: [],
      set innerHTML(val) {
        this._innerHTML = String(val);
        this.children = [];
        const idMatches = [...this._innerHTML.matchAll(/id="([^"]+)"/g)];
        for (const match of idMatches) {
          if (match[1] !== this.id) {
            const child = makeNode(match[1]);
            this.children.push(child);
            byId.set(match[1], child);
          }
        }
      },
      get innerHTML() { return this._innerHTML; },
      contains(target) {
        return this.children.includes(target);
      },
      before(node) {
        this.children = this.children.filter(c => c !== node);
        if (node?.id) byId.set(node.id, node);
      },
    };
  }

  const fileInput = {files: [{name: "f1.xlsx"}], value: "f1.xlsx"};
  const resultEl = makeNode("uploadResult-group-REQ-1");
  const counterEl = {textContent: "0"};
  byId.set("excelFile-group-REQ-1", fileInput);
  byId.set("uploadResult-group-REQ-1", resultEl);
  byId.set("combinedUploadProgressCount", counterEl);

  let nextSubSeq = 0;
  let serverActive = [];
  const context = {
    document: {
      addEventListener() {},
      getElementById(id) { return byId.get(id) || null; },
      createElement() { return makeNode(""); },
    },
    window: {},
    FormData: class { append() {} },
    previewReturnHtml: null,
    currentSubmission: null,
    currentCombinedGroupId: "GRP-1",
    currentCombinedSubmissionIds: {},
    currentCombinedRequestIds: ["REQ-1"],
    updateCombinedSubmitButton() {},
    selection: null,
    loadCurrentUser() {},
    alert(msg) { throw new Error("Unexpected alert: " + msg); },
    E: escapeHtml,
    J: serializeAttr,
    async fetchJson(url, opts = {}) {
      if (opts.method === "DELETE") {
        const sid = url.split("/").pop();
        serverActive = serverActive.filter(item => item.submission_id !== sid);
        return {status: "COMPLETED", removedSubmissionId: sid, activeSubmissions: [...serverActive]};
      }
      nextSubSeq += 1;
      const entry = {
        submission_id: `SUB-${nextSubSeq}`,
        original_name: `file_${nextSubSeq}.xlsx`,
        version: nextSubSeq,
        status: "UPLOADED",
      };
      serverActive.push(entry);
      return {
        submissionId: entry.submission_id,
        fileName: entry.original_name,
        version: entry.version,
        activeSubmissions: [...serverActive],
      };
    },
  };
  vm.createContext(context);
  vm.runInContext(fs.readFileSync("static/js/submissions.js", "utf8"), context);

  // Upload #1, #2, #3 sequentially starting with zero pre-rendered submission-actions container
  for (let i = 1; i <= 3; i += 1) {
    fileInput.files = [{name: `file_${i}.xlsx`}];
    await context.uploadExcel("REQ-1", "excelFile-group-REQ-1", "uploadResult-group-REQ-1", true);
  }
  const actionsEl = byId.get("submission-actions-REQ-1");
  assert.ok(actionsEl, "submission-actions container should exist");
  assert.equal(resultEl.contains(actionsEl), false, "actions container must not remain trapped inside uploadResult");
  assert.match(actionsEl.innerHTML, /file_1\.xlsx/);
  assert.match(actionsEl.innerHTML, /file_2\.xlsx/);
  assert.match(actionsEl.innerHTML, /file_3\.xlsx/);
  assert.match(resultEl.innerHTML, /upload-status-tag/);

  // Remove file #2 and verify files #1 & #3 stay visible
  await context.removePendingSubmission("SUB-2", "REQ-1", "uploadResult-group-REQ-1", true);
  assert.match(actionsEl.innerHTML, /file_1\.xlsx/);
  assert.doesNotMatch(actionsEl.innerHTML, /file_2\.xlsx/);
  assert.match(actionsEl.innerHTML, /file_3\.xlsx/);
  assert.match(resultEl.innerHTML, /File removed\. 2 file\(s\) active\./);
});
