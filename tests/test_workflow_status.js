const fs = require("fs");
const vm = require("vm");

const source = fs.readFileSync("static/js/workflow-status.js", "utf8");
const context = vm.createContext({});
vm.runInContext(source, context);

if (context.workflowStatusLabel("PENDING_REVIEW") !== "Waiting for Owner review") {
  throw new Error("Pending review status label is unclear.");
}
if (context.workflowStatusLabel("PENDING_REQUEST", false) !== "Waiting for Operator completion") {
  throw new Error("Non-Excel pending status label should indicate Operator completion.");
}
console.log("Workflow status labels passed.");
