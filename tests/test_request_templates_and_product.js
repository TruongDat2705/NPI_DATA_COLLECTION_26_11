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
    if (sel === '.combined-process-note[data-process-index="0"]') return {value: "Focus on wafer center"};
    return origDocQuerySelector(sel);
  };

  await context.submitCombinedRequest();
  assert.equal(requests.length, 1);
  assert.equal(requests[0].url, "/api/request-groups");
  const body = JSON.parse(requests[0].opts.body);
  assert.deepEqual([...body.processes[0].templateIds], ["TPL-1", "TPL-2"]);
  assert.equal(body.processes[0].processNote, "Focus on wafer center");
});

test("openRequestGroup displays product name and Owner template management controls", async () => {
  const workEl = {innerHTML: "", isConnected: true};
  const context = {
    role: "owner",
    currentUser: {userId: 21},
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
        can_edit_request: true,
        product_code: "PRD-1",
        product_name: "Product Alpha",
        status: "PENDING_REQUEST",
        assigned_operators: "dat op",
        assigned_operator_user_ids: [21, 22],
        can_edit_operator_note: true,
        build: "Qual",
        priority: "High",
        lot_id: "LOT-1",
        quantity: "5",
        due_date: "2026-12-12",
        operator_note: "",
        is_single_request: false,
        timeline: [],
        processes: [{
          process_order: 1,
          process_code: "WAFER_SAW",
          process_name: "Wafer Saw",
          request_id: "REQ-CHILD-1",
          status: "PENDING_REQUEST",
          assigned_operator_user_ids: [21],
          requires_excel: true,
          process_note: "Check edge chipping",
          operator_note: "Operator note <test>",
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
        }, {
          process_order: 2,
          process_code: "AOI_POST",
          process_name: "AOI Post",
          request_id: "REQ-CHILD-2",
          status: "PENDING_REVIEW",
          assigned_operator_user_ids: [22],
          requires_excel: false,
          items: [],
          selected_templates: [],
          submissions: [],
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
  assert.doesNotMatch(workEl.innerHTML, /template-received-tag|>Received</);
  assert.match(workEl.innerHTML, /Check edge chipping/);
  assert.match(workEl.innerHTML, /Edit Process Note/);
  assert.match(workEl.innerHTML, /Operator note &lt;test&gt;/);
  assert.match(
    workEl.innerHTML,
    /<\/details>\s*<details class="panel request-process-panel" open>\s*<summary class="request-process-summary">[\s\S]*2\. AOI Post/,
    "Process 1 panel must close cleanly before Process 2 panel opens",
  );
  assert.match(workEl.innerHTML, /class="request-process-jump"/);
  assert.doesNotMatch(workEl.innerHTML, /class="process-jump-pill"[^>]*data-workflow-status/);
  assert.doesNotMatch(workEl.innerHTML, /workflow-stepper/);
  // Operator view renders per-process Operator Note textareas instead of request-level textarea
  context.role = "operator";
  context.currentUser = {userId: 22};
  await context.openRequestGroup("REQ-20261208-AAA");
  assert.doesNotMatch(workEl.innerHTML, /id="combinedSubmitOperatorNote"/);
  assert.match(workEl.innerHTML, /id="operatorProcessNote-REQ-CHILD-1"/);
  assert.match(workEl.innerHTML, /id="operatorProcessNote-REQ-CHILD-2"/);
  assert.match(workEl.innerHTML, /<h3>Import File<\/h3>[\s\S]*?id="submission-actions-REQ-CHILD-1"[\s\S]*?Delete\s*<\/button>[\s\S]*?id="operatorProcessNote-REQ-CHILD-1"/);
  assert.equal((workEl.innerHTML.match(/<summary>Add Note<\/summary>/g) || []).length, 2);
});

test("submissionFileListMarkup hides template match badges while escaping XSS", () => {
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
        original_name: "<img onerror=alert(1)>.xlsx",
        version: 1,
        status: "UPLOADED",
        matched_template: {matched: true, templateId: "T1", templateName: "Chipping Extended", method: "stamp", confidence: 1.0},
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
  assert.match(html, /&lt;img onerror=alert\(1\)&gt;\.xlsx/);
  assert.doesNotMatch(html, /<img/);
  assert.doesNotMatch(html, /template-match-tag/);
  assert.doesNotMatch(html, /Template:\s/);
  assert.doesNotMatch(html, /Chipping Extended/);
  assert.doesNotMatch(html, /Peeling Form/);
  assert.doesNotMatch(html, /Template: Unmatched/);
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

test("per-process due dates forward on create, render in details editor, and appear in Step 3 Review", async () => {
  let postedBody = null;
  const reviewBox = {innerHTML: ""};
  const stepContainers = {
    1: {hidden: false},
    2: {hidden: true},
    3: {hidden: true},
  };
  const domElements = {
    combinedWizardStep1: stepContainers[1],
    combinedWizardStep2: stepContainers[2],
    combinedWizardStep3: stepContainers[3],
    combinedWizardStepNum1: {setAttribute() {}},
    combinedWizardStepNum2: {setAttribute() {}},
    combinedWizardStepNum3: {setAttribute() {}},
    combinedWizardPrevious: {hidden: true},
    combinedWizardNext: {hidden: false, textContent: ""},
    combinedWizardSubmit: {hidden: true, disabled: false, textContent: "Create Request"},
    combinedWizardReview: reviewBox,
    combinedWizardDetailsTitle: {focus() {}},
    combinedWizardReviewTitle: {focus() {}},
    combinedRequestMessage: {className: "", textContent: ""},
    combinedGroupName: {value: "Lot Per-Process"},
    combinedLot: {value: "LOT-9"},
    combinedQty: {value: "10"},
    combinedBuild: {value: "Qual"},
    combinedPriority: {value: "High"},
    combinedNote: {value: ""},
  };
  const selectorMap = {
    ".combined-operator-check:checked": [{value: "21"}],
    '.combined-process-check[data-process-index="0"]': [{checked: true}],
    '.combined-excel-required[data-process-index="0"]': [{checked: false}],
    '.combined-process-due-date[data-process-index="0"]': [{value: "2026-12-22"}],
    '.combined-process-note[data-process-index="0"]': [{value: "Check edge"}],
    '.combined-item-check[data-process-index="0"]:checked': [],
  };
  const ctx = {
    E: escapeHtml,
    J: serializeAttr,
    role: "owner",
    productData: {
      package: {PackageCode: "PKG-1"},
      product: {ProductCode: "PROD-1", ProductName: "Product Alpha"},
      processes: [{ProcessCode: "SAW", ProcessName: "Wafer Saw", DataCollection: []}],
    },
    activeOperators: [{user_id: 21, display_name: "Operator One"}],
    combinedWizardStep: 2,
    syncCombinedDynamicRequestFields() {},
    syncCombinedRequiresLaserscribe() { return false; },
    getCombinedCustomFields() { return []; },
    getCombinedTemplateLabel() { return ""; },
    alert() {},
    document: {
      getElementById: id => domElements[id] || null,
      querySelector: sel => (
        /^\[data-wizard-step="\d+"\]$/.test(sel)
          ? {setAttribute() {}, removeAttribute() {}}
          : (selectorMap[sel] || [])[0] || null
      ),
      querySelectorAll: sel => selectorMap[sel] || [],
    },
    async fetchJson(url, opts = {}) {
      if (url === "/api/request-groups" && opts.method === "POST") {
        postedBody = JSON.parse(opts.body);
        return {groupId: "REQ-2026-01"};
      }
      return {};
    },
    showRequestCreatedDialog() {},
    mainTab() {},
    loadRoleDashboard() {},
  };
  vm.createContext(ctx);
  vm.runInContext(fs.readFileSync("static/js/combined-requests.js", "utf8"), ctx);
  vm.runInContext(fs.readFileSync("static/js/combined-request-wizard.js", "utf8"), ctx);

  ctx.moveCombinedWizard(1);
  ctx.moveCombinedWizard(1);
  assert.match(reviewBox.innerHTML, /Due: 2026-12-22/);
  assert.doesNotMatch(reviewBox.innerHTML, /<dt>Due date<\/dt>/);

  await ctx.submitCombinedRequest();
  assert.ok(postedBody);
  assert.equal(postedBody.dueDate, "2026-12-22");
  assert.equal(postedBody.processes[0].dueDate, "2026-12-22");
});

test("submitCombinedRequestFiles sends files independently of process notes", async () => {
  let submittedPayload = null;
  const ctx = {
    role: "operator",
    currentCombinedRequestIds: ["REQ-1"],
    currentCombinedSubmissionIds: {"REQ-1": "SUB-1"},
    confirm: () => true,
    alert() {},
    async fetchJson(url, opts = {}) {
      if (url === "/api/request-groups/GRP-1/submit" && opts.method === "POST") {
        submittedPayload = JSON.parse(opts.body);
      }
      return {status: "PENDING_REVIEW"};
    },
    async listRequestGroups() {},
    findRequestListButton() { return null; },
  };
  vm.createContext(ctx);
  vm.runInContext(fs.readFileSync("static/js/combined-requests.js", "utf8"), ctx);

  await ctx.submitCombinedRequestFiles("GRP-1");
  assert.deepEqual(submittedPayload, {
    expectedSubmissionIds: {"REQ-1": "SUB-1"},
  });
});

test("process operator editor loads /api/operators, unassigned operator is read-only, and blank process ops do not leak", async () => {
  const urls = [];
  const listContainer = {dataset: {operatorIds: "[21]"}, innerHTML: ""};
  const workEl = {innerHTML: "", isConnected: true, querySelectorAll() { return []; }};
  const ctx = {
    E: escapeHtml,
    J: serializeAttr,
    role: "operator",
    currentUser: {user_id: 99, approved_role: "OPERATOR"},
    workspaceListSequence: 0,
    requestDetailSequence: 0,
    navigationState: {source: "request-list", listStatus: ""},
    requestHistoryFilters: {},
    window: {},
    previewReturnHtml: null,
    currentSubmission: null,
    selection: null,
    productData: {
      package: {PackageCode: "PKG"},
      product: {ProductCode: "PRD", ProductName: "Prod"},
      processes: [
        {ProcessCode: "SAW", ProcessName: "Saw", DataCollection: []},
        {ProcessCode: "AOI", ProcessName: "AOI", DataCollection: []},
      ],
    },
    activeOperators: [],
    workflowStatusLabel: s => s,
    workflowNextStep: () => "Upload workbook",
    formatSubmissionTimestamp: s => s,
    dataTable: () => "",
    checkProcessTemplateAvailability() {},
    loadCurrentUser() {},
    document: {
      addEventListener() {},
      getElementById: id => (id === "work" ? workEl : null),
      querySelector: sel => (
        sel.includes('data-process-index="0"') || sel.includes('data-process-index="1"')
          ? {checked: true}
          : null
      ),
      querySelectorAll(sel) {
        if (sel === "[id^='processOperatorsList-']") return [listContainer];
        if (sel === ".combined-operator-check:checked" || sel === '.combined-operator-check[data-process-index="0"]:checked') {
          return [{value: "21", dataset: {processOperator: "1", processIndex: "0"}}];
        }
        return [];
      },
    },
    async fetchJson(url) {
      urls.push(url);
      if (url === "/api/operators") {
        return {operators: [{user_id: 21, display_name: "Operator One"}]};
      }
      return {
        group_id: "GRP-2",
        group_name: "Lot Two",
        product_code: "PRD",
        product_name: "Prod",
        status: "PENDING_REQUEST",
        assigned_operators: "Operator One",
        is_single_request: false,
        timeline: [],
        processes: [{
          process_order: 1,
          process_code: "SAW",
          process_name: "Saw",
          request_id: "REQ-SAW",
          status: "PENDING_REQUEST",
          requires_excel: true,
          priority: "High",
          assigned_operator_user_ids: [21],
          assigned_operators: "Operator One",
          submission_uploaded_by: "Operator One",
          submissions: [{submission_id: "SUB-1", original_name: "f.xlsx", version: 1, status: "UPLOADED"}],
          items: [],
        }],
      };
    },
  };
  vm.createContext(ctx);
  vm.runInContext(fs.readFileSync("static/js/request-details.js", "utf8"), ctx);
  vm.runInContext(fs.readFileSync("static/js/submissions.js", "utf8"), ctx);
  vm.runInContext(fs.readFileSync("static/js/combined-requests.js", "utf8"), ctx);
  vm.runInContext(fs.readFileSync("static/js/combined-request-wizard.js", "utf8"), ctx);

  await ctx.loadProcessOperatorsEditors({});
  assert.ok(urls.includes("/api/operators"));
  assert.doesNotMatch(urls.join(","), /\/api\/users\/operators/);
  assert.match(listContainer.innerHTML, /Operator One/);
  assert.match(listContainer.innerHTML, /checked/);

  // Unassigned operator (99) views GRP-2 read-only (sees Assigned: Operator One, no upload/submit/note controls)
  await ctx.openRequestGroup("GRP-2");
  assert.match(workEl.innerHTML, /Assigned: Operator One/);
  assert.doesNotMatch(workEl.innerHTML, /id="combined-submit-button"/);
  assert.doesNotMatch(workEl.innerHTML, /operatorProcessNote-REQ-SAW/);
  assert.doesNotMatch(workEl.innerHTML, /uploadExcel\(/);

  // Process 1 (AOI) has no checked operator even though Process 0 (SAW) has user 21 -> AOI must NOT copy 21
  const payload = ctx.collectCombinedRequestPayload();
  assert.equal(JSON.stringify(payload.processes[0].assignedOperatorUserIds), "[21]");
  assert.equal(JSON.stringify(payload.processes[1].assignedOperatorUserIds), "[]");
  assert.match(ctx.combinedWizardError(1, payload), /Operator for each selected process/);
});
