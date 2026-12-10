const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

const context = {
  escapeHtml(value) {
    return String(value ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#039;");
  },
};

vm.createContext(context);
vm.runInContext(
  fs.readFileSync("static/js/request-details.js", "utf8"),
  context,
);

const section = context.requestNoteSection("Check <lot> labels", [
  {id: 7, changed_at: "2026-12-10T08:01:00+00:00", note: "Owner note: Newest <note>"},
  {id: 6, changed_at: "2026-12-10T08:00:00+00:00", note: "Operator reassigned."},
  {id: 5, changed_at: "2026-12-10T07:59:00+00:00", note: "Owner note: Earlier note"},
], '<form id="composer"></form>');
assert.match(section, /<h3>Notes<\/h3>/);
assert.match(section, /Check &lt;lot&gt; labels/);
assert.match(section, /datetime="2026-12-10T08:01:00\+00:00"[^>]*>[^<]+<\/time>/);
assert.match(section, /Check &lt;lot&gt; labels[\s\S]*Earlier note[\s\S]*Newest &lt;note&gt;[\s\S]*id="composer"/);
assert.doesNotMatch(section, /Operator reassigned|Owner note:/);
assert.equal(context.requestNoteSection("  "), "");

console.log("Request notes display safely when present and stay hidden when empty.");
