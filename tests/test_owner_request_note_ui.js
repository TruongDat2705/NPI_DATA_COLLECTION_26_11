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

const form = context.requestNoteForm("GRP-1", true, "requestHistoryDetail");
assert.match(form, /data-request-id="GRP-1"/);
assert.match(form, /addRequestNote\(this, true, &quot;requestHistoryDetail&quot;\)/);
assert.match(form, /aria-label="Note for this request" maxlength="1000" rows="2"/);
assert.match(form, /<button type="submit" class="primary">Add Note<\/button>/);
assert.match(context.requestNoteForm("REQ-1"), /addRequestNote\(this, false,/);
context.role = "operator";
assert.equal(context.requestNoteForm("GRP-1", true), "");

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
