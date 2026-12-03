const fs = require("fs");
const vm = require("vm");

const source = fs.readFileSync("static/js/workflow-status.js", "utf8");
const context = vm.createContext({});
vm.runInContext(source, context);

const checks = [
  ["PENDING_REQUEST", "owner", "Waiting for the assigned Operator"],
  ["PENDING_REQUEST", "operator", "Upload the workbook"],
  ["PENDING_REVIEW", "owner", "Review the submitted workbook"],
  ["PENDING_REVIEW", "admin", "overrides, not Owner review"],
  ["REJECTED", "operator", "upload a revised workbook"],
  ["APPROVED", "owner", "Request is complete"],
  ["CANCELLED", "operator", "Request is cancelled"],
];

for (const [status, role, expected] of checks) {
  const result = context.workflowNextStep(status, role);
  if (!result.includes(expected)) {
    throw new Error(`${status}/${role} guidance did not include "${expected}"`);
  }
}
if (context.workflowStatusLabel("PENDING_REVIEW") !== "Waiting for Owner review") {
  throw new Error("Pending review status label is unclear.");
}
if (context.workflowStatusLabel("PENDING_REQUEST", false) !== "Waiting for Operator completion") {
  throw new Error("Non-Excel pending status label should indicate Operator completion.");
}
if (!context.workflowNextStep("PENDING_REQUEST", "operator", false).includes("Submit Request")) {
  throw new Error("Operator next step for non-Excel process should mention Submit Request.");
}
if (!context.workflowNextStep("PENDING_REQUEST", "owner", false).includes("no Excel file required")) {
  throw new Error("Owner next step for non-Excel process should mention no Excel file required.");
}
console.log("Workflow status labels and role-specific next steps passed.");
