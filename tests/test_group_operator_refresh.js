const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

let renderedHtml = "";
let drawerHtml = "";
const fetchCalls = [];
let submitResponseError = null;
const group = {
  group_id: "GRP-1",
  group_name: "Shared request",
  status: "PENDING_REQUEST",
  product_code: "PROD-1",
  assigned_operators: "Operator One, Operator Two",
  assigned_operator_user_ids: [1, 2],
  processes: [{
    request_id: "REQ-1",
    process_order: 1,
    process_name: "Process One",
    process_code: "P1",
    status: "PENDING_REQUEST",
    assigned_operator_user_ids: [1],
    submission_id: "SUB-1",
    submission_status: "UPLOADED",
    submission_original_name: "process-one.xlsx",
    submission_version: 1,
    submission_uploaded_by: "Operator One",
    submission_uploaded_at: "2026-11-04T10:00:00",
    items: [],
  }, {
    request_id: "REQ-2",
    process_order: 2,
    process_name: "Process Two",
    process_code: "P2",
    requires_excel: 0,
    status: "PENDING_REQUEST",
    assigned_operator_user_ids: [2],
    items: [],
  }],
};
const submitButton = {disabled: true, textContent: "", dataset: {requiresExcel: "1"}};
const context = {
  role: "operator",
  currentUser: {userId: 1},
  navigationState: {listStatus: ""},
  currentCombinedGroupId: null,
  currentCombinedSubmissionIds: {},
  currentCombinedRequestIds: [],
  E(value) { return String(value ?? ""); },
  J(value) { return JSON.stringify(value); },
  async fetchJson(url, options = {}) {
    fetchCalls.push({url, options});
    if (String(url).endsWith("/submit") && submitResponseError) {
      throw submitResponseError;
    }
    if (String(url).endsWith("/submit")) return {status: "PENDING_REVIEW", remainingProcessCount: 1};
    return group;
  },
  workflowStatusLabel(value) { return value; },
  workflowNextStep(value) { return value; },
  dataTable() { return ""; },
  submissionActionsId(id) { return `submission-actions-${id}`; },
  submissionActionButtons() { return ""; },
  processTemplateDownloadArea() { return '<section>Process Template</section>'; },
  checkProcessTemplateAvailability() {},
  formatSubmissionTimestamp(value) { return value; },
  ownerRequestReviewActions() { return ""; },
  showRequestDrawer() {},
  workspaceReplaceRequest() {},
  requestHistorySelectedId: null,
  requestDetailSequence: 0,
  alert() {},
  confirmWorkflowAction() { return true; },
  document: {
    getElementById(id) {
      if (id === "work") return {isConnected: true, set innerHTML(value) { renderedHtml = value; }};
      if (id === "requestHistoryDetail") return {isConnected: true, set innerHTML(value) { drawerHtml = value; }};
      if (id === "requestHistoryLayout") return {isConnected: true};
      if (id === "process-submit-button-REQ-1") return submitButton;
      return null;
    },
    querySelectorAll() { return []; },
  },
};

vm.createContext(context);
vm.runInContext(fs.readFileSync("static/js/workspace-requests.js", "utf8"), context);
vm.runInContext(fs.readFileSync("static/js/request-details.js", "utf8"), context);
context.uploadArea = () => '<button>Replace and Preview</button>';
vm.runInContext(
  fs.readFileSync("static/js/combined-requests.js", "utf8"),
  context,
);

(async () => {
  await context.openRequestGroup("GRP-1");

  assert.match(renderedHtml, />\s*Refresh\s*</);
  assert.match(renderedHtml, /Replace and Preview/);
  assert.match(renderedHtml, /Request status:/);
  assert.doesNotMatch(renderedHtml, /Next step:/);
  assert.doesNotMatch(renderedHtml, /Any assigned Operator can upload or replace a file/);
  assert.doesNotMatch(renderedHtml, /<h3>Submit Request<\/h3>/);
  assert.doesNotMatch(renderedHtml, /id="combined-submit-button"/);
  assert.match(renderedHtml, /id="process-submit-button-REQ-1"/);
  assert.match(renderedHtml, /id="process-submit-button-REQ-2"/);
  assert.match(renderedHtml, /Submit Process/);
  assert.doesNotMatch(renderedHtml, /Complete Without Excel/);
  assert.deepEqual(context.currentCombinedRequestIds, ["REQ-1"]);
  assert.equal(context.currentCombinedSubmissionIds["REQ-1"], "SUB-1");
  assert.deepEqual([...context.currentCombinedActiveSubmissionIds["REQ-1"]], ["SUB-1"]);

  context.updateProcessSubmitButton("REQ-1", []);
  assert.equal(submitButton.disabled, true);

  context.updateProcessSubmitButton("REQ-1", ["SUB-1"]);
  assert.equal(submitButton.disabled, false);

  // Drawer mode preserves targetId on Refresh & Submit Process and auto-refreshes drawer on stale submit
  await context.openRequestGroup("GRP-1", "requestHistoryDetail");
  assert.match(drawerHtml, /onclick='openRequestGroup\("GRP-1", "requestHistoryDetail"\)'|onclick="openRequestGroup\(&quot;GRP-1&quot;, &quot;requestHistoryDetail&quot;\)"|openRequestGroup\("GRP-1", "requestHistoryDetail"\)/);
  assert.match(drawerHtml, /submitCombinedProcess\([^)]*"requestHistoryDetail"/);

  fetchCalls.length = 0;
  submitResponseError = new Error(
    "Another Operator uploaded or removed a file for this process. Refresh to review the latest files before submitting."
  );
  await context.submitCombinedProcess("GRP-1", "REQ-1", "Process One", true, "requestHistoryDetail");
  submitResponseError = null;
  assert.equal(fetchCalls[0].url, "/api/request-groups/GRP-1/processes/REQ-1/submit");
  assert.deepEqual(
    JSON.parse(fetchCalls[0].options.body),
    {expectedSubmissionIds: ["SUB-1"]}
  );
  assert.equal(fetchCalls[1].url, "/api/request-groups/GRP-1");
  assert.match(drawerHtml, /REQ-1|Refresh/);

  // Non-Excel process submits with {} and "not waiting for submission" error triggers auto-refresh
  fetchCalls.length = 0;
  await context.submitCombinedProcess("GRP-1", "REQ-2", "Process Two", false, "requestHistoryDetail");
  assert.equal(fetchCalls[0].url, "/api/request-groups/GRP-1/processes/REQ-2/submit");
  assert.deepEqual(JSON.parse(fetchCalls[0].options.body), {});
  assert.equal(fetchCalls[1].url, "/api/request-groups/GRP-1");

  fetchCalls.length = 0;
  submitResponseError = new Error("This process is not waiting for submission.");
  await context.submitCombinedProcess("GRP-1", "REQ-1", "Process One", true, "requestHistoryDetail");
  submitResponseError = null;
  assert.equal(fetchCalls[0].url, "/api/request-groups/GRP-1/processes/REQ-1/submit");
  assert.equal(fetchCalls[1].url, "/api/request-groups/GRP-1");

  context.currentUser = {userId: 2};
  await context.openRequestGroup("GRP-1", "requestHistoryDetail");
  assert.match(drawerHtml, /Replace and Preview/);
  assert.match(drawerHtml, /id="process-submit-button-REQ-1"/);
  assert.match(drawerHtml, /id="process-submit-button-REQ-2"/);
  group.processes[1].status = "PENDING_REVIEW";
  await context.openRequestGroup("GRP-1", "requestHistoryDetail");
  assert.match(drawerHtml, /id="process-submit-button-REQ-1"/);
  assert.doesNotMatch(drawerHtml, /id="process-submit-button-REQ-2"/);
  context.currentUser = {userId: 3};
  await context.openRequestGroup("GRP-1", "requestHistoryDetail");
  assert.doesNotMatch(drawerHtml, /Replace and Preview/);
  assert.doesNotMatch(drawerHtml, /id="process-submit-button-/);

  console.log("Operators can refresh shared uploads without duplicating process files.");
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
