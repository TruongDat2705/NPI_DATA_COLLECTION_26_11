const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

let renderedHtml = "";
const requestData = {
  request_id: "REQ-1",
  product_name: "Product",
  process_name: "Assembly",
  status: "PENDING_REVIEW",
  assigned_operator_name: "Operator",
  submissions: [{
    submission_id: "SUB-1",
    original_name: "report.xlsx",
    version: 1,
  }],
  items: [],
  timeline: [],
};
const context = {
  role: "owner",
  currentRequest: null,
  navigationState: {},
  E(value) { return String(value ?? ""); },
  workflowStatusLabel(value) { return value; },
  workflowNextStep(value) { return value; },
  dataTable() { return ""; },
  submissionActionsId(id) { return `submission-actions-${id}`; },
  submissionActionButtons() { return ""; },
  formatSubmissionTimestamp() { return ""; },
  async fetchJson() { return requestData; },
  document: {
    querySelectorAll() { return []; },
    getElementById(id) {
      if (id === "work") return {set innerHTML(value) { renderedHtml = value; }};
      return null;
    },
  },
};

vm.createContext(context);
vm.runInContext(
  fs.readFileSync("static/js/request-details.js", "utf8"),
  context,
);

(async () => {
  await context.openRequest("REQ-1", "notification");

  assert.match(renderedHtml, /REQ-1/);
  assert.doesNotMatch(renderedHtml, /Transfer Operator|Transfer Request/);
  assert.doesNotMatch(renderedHtml, /review\('(approve|reject)', this\)/);

  await context.openRequest("REQ-1", "request-list");
  assert.match(renderedHtml, /Transfer Operator/);
  assert.match(renderedHtml, /review\('approve', this\)"\s*>\s*Approve Request/);

  // Grouped child request delegates to whole-Request view
  const openedGroups = [];
  context.openRequestGroup = groupId => {
    openedGroups.push(groupId);
    return groupId;
  };
  const prevFetch = context.fetchJson;
  context.fetchJson = async () => ({...requestData, request_id: "REQ-CHILD-1", request_group_id: "GRP-9"});
  await context.openRequest("REQ-CHILD-1", "notification");
  assert.deepEqual(openedGroups, ["GRP-9"]);
  context.fetchJson = prevFetch;

  console.log("Notification navigation opens request details without Owner controls.");
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
