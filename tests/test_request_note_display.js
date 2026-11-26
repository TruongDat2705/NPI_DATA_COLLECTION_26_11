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

const section = context.requestNoteSection("Check <lot> labels");
assert.match(section, /<h3>Note<\/h3>/);
assert.match(section, /Check &lt;lot&gt; labels/);
assert.equal(context.requestNoteSection("  "), "");

console.log("Request notes display safely when present and stay hidden when empty.");
