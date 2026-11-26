const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

const groups = [
  {
    group_id: "GRP-1",
    group_name: "Lot Alpha",
    product_name: "Product",
    product_code: "P-1",
    due_date: "2026-12-01",
    assigned_operators: "Operator One",
    created_by: "Owner One",
    status: "PENDING_REQUEST",
    process_count: 1,
    is_single_request: false,
    processes: [{request_id: "REQ-1", process_name: "Assembly"}],
  },
  {
    group_id: "REQ-2",
    request_id: "REQ-2",
    group_name: "Inspection",
    product_name: "Product",
    product_code: "P-2",
    due_date: "2026-12-12",
    assigned_operators: "Operator Two",
    status: "PENDING_REQUEST",
    process_count: 1,
    is_single_request: true,
    processes: [{request_id: "REQ-2", process_name: "Inspection"}],
  },
];
let renderedHtml = "";
let initialHtml = "";
let detailHtml = "";
let searchListener;
const requestRows = [
  {
    dataset: {groupId: "GRP-1"},
    attributes: {},
    setAttribute(name, value) { this.attributes[name] = value; },
    focus() { this.focused = true; },
  },
  {
    dataset: {groupId: "REQ-2"},
    attributes: {},
    setAttribute(name, value) { this.attributes[name] = value; },
    focus() { this.focused = true; },
  },
];
const searchInput = {
  value: "",
  focus() { this.focused = true; },
  addEventListener(name, callback) {
    if (name === "input") searchListener = callback;
  },
};
const input = () => ({
  value: "",
  focus() { this.focused = true; },
  addEventListener(name, callback) {
    if (name === "input") searchListener = callback;
  },
});
const elements = {
  work: {set innerHTML(value) { initialHtml = value; }},
  requestHistoryLayout: {},
  requestHistoryDetail: {
    get innerHTML() { return detailHtml; },
    set innerHTML(value) { detailHtml = value; },
  },
  workflow: {classList: {contains() { return false; }}},
  requestHistorySummary: {textContent: ""},
  requestHistorySearch: searchInput,
  requestHistoryProduct: input(),
  requestHistoryDueFrom: input(),
  requestHistoryDueTo: input(),
  requestHistoryOperator: input(),
  requestHistoryClear: {
    addEventListener(name, callback) {
      if (name === "click") this.onClick = callback;
    },
  },
  requestHistoryResults: {set innerHTML(value) { renderedHtml = value; }},
};
const context = {
  navigationState: {listStatus: ""},
  requestHistoryFilters: {},
  requestHistorySelectedId: null,
  role: "owner",
  E(value) { return String(value ?? ""); },
  J(value) { return JSON.stringify(value); },
  navOn() {},
  workflowStatusLabel(value) { return value; },
  async fetchJson(url) {
    if (url.startsWith("/api/request-groups/")) {
      return {
        group_id: "GRP-1",
        group_name: "Lot Alpha",
        processes: [],
        is_single_request: false,
        status: "PENDING_REQUEST",
      };
    }
    return groups;
  },
  document: {
    getElementById(id) { return elements[id] || null; },
    querySelectorAll(selector) {
      return selector === ".request-history-row" ? requestRows : [];
    },
    querySelector(selector) {
      return selector === '.request-history-row[aria-pressed="true"]'
        ? requestRows.find(row => row.attributes["aria-pressed"] === "true")
        : null;
    },
  },
  workflowNextStep(status) { return status; },
  checkProcessTemplateAvailability() {},
  updateCombinedSubmitButton() {},
};

vm.createContext(context);
vm.runInContext(
  fs.readFileSync("static/js/combined-requests.js", "utf8"),
  context,
);

(async () => {
  await context.listRequestGroups();
  assert.match(initialHtml, /Search request ID or name/);
  assert.match(initialHtml, /requestHistoryLayout/);
  assert.match(initialHtml, /Select a request to view its details/);
  assert.match(renderedHtml, /request-history-row/);
  assert.match(renderedHtml, /Lot Alpha/);

  searchInput.value = "lot alpha";
  searchListener();
  assert.match(renderedHtml, /GRP-1/);
  assert.doesNotMatch(renderedHtml, /REQ-2/);

  searchInput.value = "req-2";
  searchListener();
  assert.match(renderedHtml, /REQ-2/);
  assert.doesNotMatch(renderedHtml, /GRP-1/);

  elements.requestHistorySearch.value = "";
  elements.requestHistoryProduct.value = "P-2";
  searchListener();
  assert.match(renderedHtml, /REQ-2/);
  assert.doesNotMatch(renderedHtml, /GRP-1/);

  elements.requestHistoryProduct.value = "";
  elements.requestHistoryDueFrom.value = "2026-12-10";
  elements.requestHistoryDueTo.value = "2026-12-31";
  searchListener();
  assert.match(renderedHtml, /REQ-2/);
  assert.doesNotMatch(renderedHtml, /GRP-1/);

  elements.requestHistoryDueFrom.value = "";
  elements.requestHistoryDueTo.value = "";
  elements.requestHistoryOperator.value = "operator one";
  searchListener();
  assert.match(renderedHtml, /GRP-1/);
  assert.doesNotMatch(renderedHtml, /REQ-2/);

  elements.requestHistoryOperator.value = "";
  elements.requestHistorySearch.value = "lot alpha";
  searchListener();
  await context.listRequestGroups();
  assert.match(initialHtml, /value="lot alpha"/);
  assert.match(renderedHtml, /GRP-1/);
  assert.doesNotMatch(renderedHtml, /REQ-2/);

  elements.requestHistoryClear.onClick();
  assert.equal(elements.requestHistorySearch.value, "");
  assert.equal(elements.requestHistoryOperator.value, "");
  assert.match(renderedHtml, /GRP-1/);
  assert.match(renderedHtml, /REQ-2/);
  assert.equal(elements.requestHistorySearch.focused, true);

  const listMarkup = initialHtml;
  await context.openRequestGroup("GRP-1", "requestHistoryDetail");
  assert.match(detailHtml, /GRP-1/);
  assert.doesNotMatch(detailHtml, /Back to request list/);
  assert.doesNotMatch(detailHtml, /onclick="listRequestGroups/);
  assert.equal(initialHtml, listMarkup, "opening a request keeps the list in place");
  assert.equal(requestRows[0].attributes["aria-pressed"], "true");

  await context.listRequestGroups("PENDING_REQUEST", null, false, "GRP-1");
  assert.match(detailHtml, /GRP-1/);
  assert.match(initialHtml, /requestHistoryLayout/);
  assert.match(initialHtml, /value=""/);
  assert.equal(context.requestHistorySelectedId, "GRP-1");

  context.role = "admin";
  await context.listRequestGroups();
  assert.match(renderedHtml, /Owner One/);
  assert.match(renderedHtml, /Operator One/);

  console.log("Request history search matches request names and IDs.");
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
