const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

const context = {
  E(value) {
    return String(value ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#39;");
  },
  J(value) {
    return JSON.stringify(value).replaceAll('"', "&quot;");
  },
  role: "owner",
};
vm.createContext(context);
vm.runInContext(fs.readFileSync("static/js/combined-requests.js", "utf8"), context);

const readyProcess = {
  request_id: "REQ-1",
  status: "PENDING_REVIEW",
  submission_id: "SUB-1",
  submission_status: "SUBMITTED",
};
const singleActions = context.ownerRequestReviewActions({
  group_id: "REQ-1",
  is_single_request: true,
  processes: [readyProcess],
});
assert.match(singleActions, /Review Request/);
assert.match(singleActions, /reviewRequestGroup\(&quot;REQ-1&quot;, 'REJECTED'\)/);
assert.match(singleActions, /reviewRequestGroup\(&quot;REQ-1&quot;, 'APPROVED'\)/);

const multipleActions = context.ownerRequestReviewActions({
  group_id: "GRP-1",
  is_single_request: false,
  processes: [
    readyProcess,
    {
      request_id: "REQ-2",
      status: "APPROVED",
      submission_id: "SUB-2",
      submission_status: "SUBMITTED",
    },
  ],
});
assert.match(multipleActions, /Review Combined Request/);
assert.equal((multipleActions.match(/reviewRequestGroup\(/g) || []).length, 2);

const partialActions = context.ownerRequestReviewActions({
  group_id: "GRP-2",
  processes: [
    readyProcess,
    {
      request_id: "REQ-3",
      status: "PENDING_REQUEST",
      submission_id: null,
      submission_status: null,
    },
  ],
});
assert.match(partialActions, /Review Combined Request/);
assert.equal(context.ownerRequestReviewActions({
  group_id: "GRP-3",
  processes: [{
    request_id: "REQ-4",
    status: "PENDING_REQUEST",
    submission_id: null,
    submission_status: null,
  }],
}), "");
context.role = "operator";
assert.equal(context.ownerRequestReviewActions({
  group_id: "REQ-1",
  is_single_request: true,
  processes: [readyProcess],
}), "");

console.log("One aggregate Owner review action appears for ready single and combined requests.");
