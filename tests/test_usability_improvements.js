const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

function createDomStubs(initialElements = {}) {
  const elements = {...initialElements};
  return {
    elements,
    document: {
      getElementById(id) {
        return elements[id] || null;
      },
      querySelectorAll() {
        return [];
      },
      querySelector() {
        return null;
      },
      addEventListener() {},
    },
  };
}

// 1. uploadArea pre-enables Submit for Review when an UPLOADED submission exists,
//    and keeps it disabled when no UPLOADED submission exists.
{
  const context = {
    role: "operator",
    E: v => String(v ?? ""),
    J: v => JSON.stringify(v ?? ""),
  };
  vm.createContext(context);
  vm.runInContext(fs.readFileSync("static/js/request-details.js", "utf8"), context);

  const readyMarkup = context.uploadArea("REQ-1", "", false, true, "SUB-99");
  assert.doesNotMatch(readyMarkup, /\bdisabled\b/);
  assert.match(readyMarkup, /data-submission-id="SUB-99"/);
  assert.match(readyMarkup, /Replace File/);

  const unreadyMarkup = context.uploadArea("REQ-1", "", false, true, "");
  assert.match(unreadyMarkup, /\bdisabled\b/);
  assert.doesNotMatch(unreadyMarkup, /data-submission-id=/);
}

// 2. uploadExcel updates inline buttons without calling openPreview, and openPreview /
//    returnFromPreview restore inside #requestHistoryDetail when in split-view.
(async () => {
  const submitButton = {disabled: true, dataset: {}};
  const resultContainer = {innerHTML: ""};
  const detailPane = {
    innerHTML: "<p>Original split detail</p>",
    querySelectorAll() { return []; },
  };
  const workPane = {
    innerHTML: "<p>Split layout outer</p>",
    querySelectorAll() { return []; },
  };
  const {document} = createDomStubs({
    excelFile: {files: [{name: "data.xlsx"}]},
    uploadResult: resultContainer,
    "uploadResult-submit-button": submitButton,
    requestHistoryDetail: detailPane,
    work: workPane,
    previewDownloadButton: {addEventListener() {}},
  });
  let openPreviewCalls = 0;
  const context = {
    document,
    window: {},
    previewReturnHtml: null,
    currentSubmission: null,
    currentCombinedGroupId: null,
    currentCombinedSubmissionIds: {},
    selection: null,
    FormData: class { append() {} },
    alert(msg) { throw new Error(`Unexpected alert: ${msg}`); },
    loadCurrentUser() {},
    E: v => String(v ?? ""),
    J: v => JSON.stringify(v ?? ""),
    async fetchJson(url) {
      if (url.includes("/upload")) {
        return {submissionId: "SUB-NEW"};
      }
      if (url.includes("/preview")) {
        openPreviewCalls += 1;
        return {
          fileName: "data.xlsx",
          sheetName: "Sheet1",
          sheets: ["Sheet1"],
          startRow: 1,
          columnLabels: ["A"],
          rows: [["Val"]],
          images: [],
        };
      }
      return {};
    },
  };
  vm.createContext(context);
  vm.runInContext(fs.readFileSync("static/js/submissions.js", "utf8"), context);

  await context.uploadExcel("REQ-1", "excelFile", "uploadResult", false);
  assert.equal(openPreviewCalls, 0, "uploadExcel should not auto-open preview");
  assert.equal(submitButton.disabled, false);
  assert.equal(submitButton.dataset.submissionId, "SUB-NEW");
  assert.match(resultContainer.innerHTML, />Preview<\/button>/);

  await context.openPreview("SUB-NEW", "Sheet1");
  assert.equal(openPreviewCalls, 1);
  assert.match(detailPane.innerHTML, /Workbook Preview:/);
  assert.equal(workPane.innerHTML, "<p>Split layout outer</p>");

  context.returnFromPreview();
  assert.equal(detailPane.innerHTML, "<p>Original split detail</p>");
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});

// 3. combined-requests.js: Rejection banner, timeline, inline review textarea,
//    confirmation guards, explicit drawer selection, and filter datalists.
(async () => {
  const fetchCalls = [];
  const alerts = [];
  let confirmResult = false;
  let confirmPrompt = "";
  let detailHtml = "";
  let workHtml = "";
  let resultsHtml = "";

  const noteInput = {
    value: "",
    focused: false,
    focus() { this.focused = true; },
  };
  const makeInput = () => ({value: "", focus() {}, addEventListener() {}});
  const elements = {
    work: {isConnected: true, querySelector() {return null;}, set innerHTML(v) { workHtml = v; }},
    requestHistoryLayout: {},
    requestHistoryDetail: {isConnected: true, set innerHTML(v) { detailHtml = v; }},
    workflow: {classList: {contains() { return false; }}},
    requestHistorySummary: {textContent: ""},
    requestHistorySearch: makeInput(),
    requestHistoryProduct: makeInput(),
    requestHistoryDueFrom: makeInput(),
    requestHistoryDueTo: makeInput(),
    requestHistoryOperator: makeInput(),
    requestHistoryStatus: makeInput(),
    requestHistorySort: makeInput(),
    requestHistoryStats: {innerHTML: ""},
    requestDrawer: {open: false, showModal() {this.open = true;}, close() {this.open = false;}, addEventListener() {}},
    requestHistoryClear: {addEventListener() {}},
    requestHistoryResults: {set innerHTML(v) { resultsHtml = v; }},
    ownerReviewNote: noteInput,
  };

  const groups = [
    {
      group_id: "REQ-FIRST",
      group_name: "First Lot",
      product_code: "PROD-A",
      product_name: "Alpha",
      assigned_operators: "Op One, Op Two",
      status: "REJECTED",
      process_count: 1,
      processes: [{request_id: "REQ-FIRST", process_name: "Wire Bond"}],
    },
  ];
  const groupDetail = {
    group_id: "REQ-FIRST",
    group_name: "First Lot",
    created_by: "Owner One",
    can_edit_request: true,
    product_code: "PROD-A",
    status: "REJECTED",
    review_note: "Missing unit IDs on Sheet 1.",
    reviewed_by: "Owner One",
    reviewed_at: "2026-11-18T10:00:00",
    is_single_request: true,
    timeline: [{
      old_status: "PENDING_REVIEW",
      new_status: "REJECTED",
      changed_by: "Owner One",
      changed_at: "2026-11-18T10:00:00",
      note: "Missing unit IDs on Sheet 1.",
    }],
    processes: [{
      request_id: "REQ-FIRST",
      process_order: 1,
      process_name: "Wire Bond",
      process_code: "WB",
      status: "REJECTED",
      requires_excel: 1,
      submission_id: "SUB-1",
      submission_status: "SUBMITTED",
      items: [],
    }],
  };

  const context = {
    role: "owner",
    navigationState: {listStatus: ""},
    requestHistoryFilters: {},
    requestHistorySelectedId: null,
    currentCombinedGroupId: null,
    currentCombinedSubmissionIds: {},
    currentCombinedRequestIds: [],
    window: {
      confirm(message) {
        confirmPrompt = message;
        return confirmResult;
      },
    },
    alert(message) { alerts.push(message); },
    E: v => String(v ?? ""),
    J: v => JSON.stringify(v ?? ""),
    navOn() {},
    workflowStatusLabel: v => v,
    workflowNextStep: v => v,
    dataTable: () => "",
    submissionActionsId: id => `submission-actions-${id}`,
    submissionActionButtons: () => "",
    uploadArea: () => "",
    processTemplateDownloadArea: () => "",
    checkProcessTemplateAvailability() {},
    formatSubmissionTimestamp: v => v,
    formatActivityDate: v => v,
    document: {
      getElementById: id => elements[id] || null,
      querySelectorAll: () => [],
      querySelector: () => null,
    },
    async fetchJson(url, options) {
      fetchCalls.push({url, options});
      if (url === "/api/request-groups?scope=history") return groups;
      if (url === "/api/request-groups/REQ-FIRST") return groupDetail;
      return {status: "OK"};
    },
  };
  vm.createContext(context);
  vm.runInContext(fs.readFileSync("static/js/workspace-requests.js", "utf8"), context);
  vm.runInContext(fs.readFileSync("static/js/request-details.js", "utf8"), context);
  vm.runInContext(fs.readFileSync("static/js/combined-requests.js", "utf8"), context);

  await context.listRequestGroups();
  assert.match(workHtml, /<datalist id="requestHistoryProductOptions">/);
  assert.match(workHtml, /<option value="PROD-A">Alpha \(PROD-A\)<\/option>/);
  assert.match(workHtml, /<datalist id="requestHistoryOperatorOptions">/);
  assert.match(workHtml, /<option value="Op One"><\/option>/);
  assert.match(workHtml, /<option value="Op Two"><\/option>/);
  assert.match(resultsHtml, /REQ-FIRST/);
  assert.equal(detailHtml, "", "queue remains unobstructed until a request is selected");
  await context.openRequestGroup("REQ-FIRST", "requestHistoryDetail");
  assert.match(detailHtml, /Rejection Reason/);
  assert.match(detailHtml, /Missing unit IDs on Sheet 1\./);
  assert.match(detailHtml, /Request Timeline/);
  assert.match(detailHtml, /Add Note/);

  groupDetail.can_edit_request = false;
  await context.openRequestGroup("REQ-FIRST", "requestHistoryDetail");
  assert.match(detailHtml, /Owner: <b>Owner One<\/b>/);
  assert.match(detailHtml, /Read only/);
  assert.match(detailHtml, /Request Timeline/);
  assert.doesNotMatch(detailHtml, /Add Note|Cancel Request|Edit Process Note|Review Request|Manage Templates/);
  groupDetail.can_edit_request = true;

  // Test inline textarea validation on Reject
  const reviewMarkup = context.ownerRequestReviewActions({
    ...groupDetail,
    status: "PENDING_REVIEW",
    processes: [{...groupDetail.processes[0], status: "PENDING_REVIEW"}],
  });
  assert.match(reviewMarkup, /id="ownerReviewNote"/);

  const callsBeforeReview = fetchCalls.length;
  noteInput.value = "";
  await context.reviewRequestGroup("REQ-FIRST", "REJECTED");
  assert.equal(fetchCalls.length, callsBeforeReview, "empty rejection note blocks POST");
  assert.equal(noteInput.focused, true);
  assert.equal(alerts.at(-1), "A rejection reason is required.");

  // Cancel confirmation blocks POST
  noteInput.value = "Need clearer measurements";
  confirmResult = false;
  await context.reviewRequestGroup("REQ-FIRST", "REJECTED");
  assert.equal(fetchCalls.length, callsBeforeReview, "cancelled confirm blocks POST");
  assert.match(confirmPrompt, /Reject request REQ-FIRST\?/);

  // Accepted confirmation sends POST with inline note
  confirmResult = true;
  await context.reviewRequestGroup("REQ-FIRST", "REJECTED");
  assert.equal(fetchCalls.length, callsBeforeReview + 2); // POST + refresh GET
  assert.equal(fetchCalls[callsBeforeReview].url, "/api/request-groups/REQ-FIRST/review");
  assert.deepEqual(
    JSON.parse(fetchCalls[callsBeforeReview].options.body),
    {decision: "REJECTED", note: "Need clearer measurements"}
  );

  // Approval sends one request without a confirmation or success dialog.
  confirmPrompt = "";
  confirmResult = false;
  noteInput.value = "";
  const approval = {disabled: false, isConnected: true, closest() { return null; }};
  const rejectButton = {disabled: false};
  approval.parentElement = {querySelectorAll: () => [approval, rejectButton]};
  const callsBeforeApproval = fetchCalls.length;
  const alertsBeforeApproval = alerts.length;
  const approvalResult = context.reviewRequestGroup("REQ-FIRST", "APPROVED", approval);
  assert.equal(approval.disabled, true);
  assert.equal(rejectButton.disabled, true);
  await context.reviewRequestGroup("REQ-FIRST", "APPROVED", approval);
  await approvalResult;
  assert.equal(confirmPrompt, "");
  assert.equal(alerts.length, alertsBeforeApproval);
  assert.equal(fetchCalls.length, callsBeforeApproval + 2); // POST + refresh GET
  assert.deepEqual(JSON.parse(fetchCalls[callsBeforeApproval].options.body), {decision: "APPROVED", note: ""});

  // Complete without Excel respects confirmation
  const callsBeforeComplete = fetchCalls.length;
  confirmResult = false;
  await context.completeRequestWithoutExcel("REQ-FIRST", "REQ-FIRST");
  assert.equal(fetchCalls.length, callsBeforeComplete, "cancelled confirm blocks completeWithoutExcel");

  // 4. Overdue filter, overdue day badges, and due-date validation
  let overdueChangeListener;
  const overdueCheckbox = {
    checked: false,
    addEventListener(name, cb) {
      if (name === "change") overdueChangeListener = cb;
    },
  };
  const ownerDueDateInput = {value: "", focus() { this.focused = true; }};
  const ownerDueDateNote = {value: ""};
  elements.requestHistoryOverdueOnly = overdueCheckbox;
  elements.ownerDueDateInput = ownerDueDateInput;
  elements.ownerDueDateNote = ownerDueDateNote;
  groups.push({
    group_id: "REQ-OVERDUE",
    group_name: "Very Old Lot",
    product_code: "PROD-B",
    product_name: "Beta",
    due_date: "2020-01-01",
    assigned_operators: "Op One",
    status: "PENDING_REQUEST",
    process_count: 1,
    processes: [{request_id: "REQ-OVERDUE", process_name: "Test"}],
  });
  groups.push({group_id: "REQ-NODATE", group_name: "Unscheduled", status: "PENDING_REQUEST", processes: []});
  groupDetail.due_date = "2020-01-01";
  groupDetail.processes[0].due_date = "2020-01-01";
  await context.listRequestGroups();
  assert.match(workHtml, /id="requestHistoryOverdueOnly"/);
  assert.match(resultsHtml, /Overdue \d+d/);
  await context.openRequestGroup("REQ-FIRST", "requestHistoryDetail");
  assert.match(detailHtml, /Overdue \d+d/);
  assert.doesNotMatch(detailHtml, /Next Due Date|<div>Priority: <b>/);
  assert.doesNotMatch(detailHtml, /Manage Request Priority \/ Schedule \/ Status/);
  assert.match(detailHtml, /Cancellation Reason/);
  assert.match(detailHtml, />Cancel Request<\/button>/);
  assert.equal(context.ownerRequestCancelForm({status: "APPROVED"}), "");

  overdueCheckbox.checked = true;
  overdueChangeListener();
  assert.match(resultsHtml, /REQ-OVERDUE/);
  assert.match(resultsHtml, /REQ-FIRST/, "refreshed due date is reflected in the queue");
  assert.doesNotMatch(resultsHtml, /REQ-NODATE/);

  // Due-date update validation, confirmation, and POST
  const callsBeforeDue = fetchCalls.length;
  ownerDueDateInput.value = "";
  await context.updateRequestGroupDueDate("REQ-FIRST");
  assert.equal(ownerDueDateInput.focused, true);
  assert.equal(fetchCalls.length, callsBeforeDue);

  ownerDueDateInput.value = "2027-02-01";
  ownerDueDateNote.value = "Rescheduled";
  confirmResult = true;
  await context.updateRequestGroupDueDate("REQ-FIRST");
  assert.equal(fetchCalls[callsBeforeDue].url, "/api/request-groups/REQ-FIRST/due-date");
  assert.deepEqual(
    JSON.parse(fetchCalls[callsBeforeDue].options.body),
    {dueDate: "2027-02-01", note: "Rescheduled"}
  );

  // Dashboard overdue day count
  const dashCtx = {
    role: "owner",
    E: v => String(v ?? ""),
    J: v => JSON.stringify(v ?? ""),
    workflowStatusLabel: v => v,
  };
  vm.createContext(dashCtx);
  vm.runInContext(fs.readFileSync("static/js/dashboard.js", "utf8"), dashCtx);
  const queueMarkup = dashCtx.dashboardActionQueue({
    total: 1,
    items: [{
      group_id: "REQ-OLD",
      request_name: "Very Old",
      due_date: "2020-01-01",
      status: "PENDING_REQUEST",
      process_count: 1,
    }],
  });
  assert.match(queueMarkup, /Overdue · 2020-01-01 \(\d+d\)/);

  console.log("Usability improvements (rejection banner, timeline, upload UX, drawer selection, confirmations & overdue handling) passed.");
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
