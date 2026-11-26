const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

const context = {
  role: "owner",
  formatActivityDate(value) {
    return value;
  },
  workflowStatusLabel(value) {
    return value;
  },
};

vm.createContext(context);
vm.runInContext(fs.readFileSync("static/js/request-details.js", "utf8"), context);

assert.match(context.ownerRequestNoteForm(), /id="ownerRequestNote"/);
context.role = "operator";
assert.equal(context.ownerRequestNoteForm(), "");

const timeline = context.requestTimelineSection([{
  old_status: "PENDING_REVIEW",
  new_status: "PENDING_REVIEW",
  changed_by: "Test Owner",
  changed_at: "2026-11-04T08:00:00",
  note: "Owner note: <verify> the lot label",
}]);
assert.match(timeline, /Owner note/);
assert.match(timeline, /&lt;verify&gt; the lot label/);

console.log("Owner note entry is restricted and safely rendered in request timeline.");
