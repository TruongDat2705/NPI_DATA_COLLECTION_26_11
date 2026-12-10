const REQUEST_STATUS_LABELS = {
  PENDING_REQUEST: "Waiting for Operator upload",
  ASSIGNED: "Assigned to Operator",
  PENDING_REVIEW: "Waiting for Owner review",
  APPROVED: "Approved",
  REJECTED: "Rejected — resubmission needed",
  CANCELLED: "Cancelled",
};

function workflowStatusLabel(status, requiresExcel = true) {
  if (requiresExcel === false && status === "PENDING_REQUEST") {
    return "Waiting for Operator completion";
  }
  return REQUEST_STATUS_LABELS[status] || String(status || "Unknown").replaceAll("_", " ");
}
