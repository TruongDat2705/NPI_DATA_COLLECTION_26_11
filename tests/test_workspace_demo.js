const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

const html = fs.readFileSync("docs/demos/workspace-demo.html", "utf8");
const script = html.match(/<script>([\s\S]*?)<\/script>/)?.[1];
assert.ok(script, "The offline demo should include its standalone script.");
new vm.Script(script);
assert.doesNotMatch(html, /<(?:script|link)[^>]+(?:src|href)=/i,
  "The demo should not need external scripts or styles.");
assert.doesNotMatch(script, /\b(?:fetch|XMLHttpRequest|WebSocket)\s*\(/,
  "The demo must not call production or external APIs.");

const inputs = {
  search: { value: "" },
  status: { value: "" },
  product: { value: "" },
  sort: { value: "due" },
};
const context = vm.createContext({
  document: { getElementById: id => inputs[id] },
});
vm.runInContext(script.slice(0, script.lastIndexOf('document.querySelectorAll("nav button").forEach')), context);
const evaluate = expression => JSON.parse(vm.runInContext(`JSON.stringify(${expression})`, context));
const statuses = () => evaluate("filteredRequests().map(item => item.status)");

assert.deepEqual(statuses(), ["review", "rejected", "review"],
  "Owners should see review and returned work in their attention queue.");
vm.runInContext('role = "OPERATOR"', context);
assert.deepEqual(statuses(), ["rejected", "pending", "pending"],
  "Operators should see returned work and missing uploads, not Owner reviews.");
vm.runInContext('role = "ADMIN"', context);
assert.equal(statuses().length, 5, "Admin attention should exclude approved requests.");

vm.runInContext('filter = "active"', context);
assert.equal(statuses().length, 5, "The active KPI must show exactly five active records.");
assert.ok(!statuses().includes("approved"));
vm.runInContext('filter = "overdue"', context);
assert.equal(statuses().length, 2, "Closed requests must not be treated as overdue.");
assert.deepEqual(evaluate("filteredRequests().map(item => item.id)"), ["DEMO-0142", "DEMO-0143"]);

vm.runInContext('filter = "all"', context);
inputs.search.value = "sic-2612-d";
assert.deepEqual(evaluate("filteredRequests().map(item => item.id)"), ["DEMO-0145"],
  "Search should match a lot without case sensitivity.");
inputs.product.value = "TO247 IGBT";
assert.equal(statuses().length, 0, "Product and text filters should be combined.");
inputs.search.value = "";
inputs.status.value = "approved";
assert.deepEqual(statuses(), ["approved"]);
inputs.status.value = "";
inputs.product.value = "";
inputs.sort.value = "priority";
assert.deepEqual(evaluate("filteredRequests().map(item => item.priority)"),
  ["High", "High", "Medium", "Medium", "Low", "Low"]);
assert.equal(evaluate('escape("<script>&\\\"\\\'")'), "&lt;script&gt;&amp;&quot;&#39;",
  "Sample user text must render as text, not markup.");
console.log("Offline workspace demo: role queues, KPI filters, search, sorting, and escaping pass.");
