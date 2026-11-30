const assert = require("node:assert/strict");
const fs = require("node:fs");

const html = fs.readFileSync("static/index.html", "utf8");
const dialogs = [...html.matchAll(/<dialog\b([^>]*)>([\s\S]*?)<\/dialog>/g)];

assert.ok(dialogs.length > 0, "The main page should include its dialogs.");
for (const [, attributes, content] of dialogs) {
  const labelId = attributes.match(/\baria-labelledby="([^"]+)"/)?.[1];
  assert.ok(labelId, "Every dialog should have an accessible title.");
  assert.match(
    content,
    new RegExp(`<h[1-6]\\b[^>]*\\bid="${labelId}"`),
    `Dialog title "${labelId}" should reference a heading inside the dialog.`,
  );
}

const requirementSearch = html.match(/<input\b[^>]*\bid="rq"[^>]*>/)?.[0] || "";
assert.match(
  requirementSearch,
  /\baria-label="[^"]+"/,
  "The requirement search input should have an accessible name.",
);

for (const feedbackId of [
  "ticketFormMessage",
  "profileFeedback",
  "passwordChangeFeedback",
]) {
  const feedback = html.match(
    new RegExp(`<[^>]+\\bid="${feedbackId}"[^>]*>`),
  )?.[0] || "";
  assert.match(
    feedback,
    /\brole="status"/,
    `${feedbackId} should announce asynchronous feedback to screen readers.`,
  );
}

console.log("Main-page dialogs, search, and feedback have accessible names and announcements.");
