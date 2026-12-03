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

function workflowNextStep(status, viewerRole, requiresExcel = true) {
  if (requiresExcel === false) {
    if (status === "PENDING_REQUEST") {
      if (viewerRole === "operator") {
        return "Excel file not required. Click Submit Request below when ready to send the Request for Owner review.";
      }
      if (viewerRole === "owner") {
        return "Waiting for the Operator to submit the Request (no Excel file required for this process).";
      }
      return "Waiting for Request submission (no Excel file required for this process).";
    }
    if (status === "REJECTED" && viewerRole === "operator") {
      return "Review the rejection note, then click Submit Request below when ready.";
    }
  }
  const steps = {
    PENDING_REQUEST: {
      owner: "Waiting for the assigned Operator to upload and submit the workbook.",
      operator: "Upload the workbook, preview it, and submit it for Owner review.",
      admin: "Waiting for the assigned Operator to upload and submit the workbook.",
    },
    ASSIGNED: {
      owner: "Waiting for the assigned Operator to upload and submit the workbook.",
      operator: "Upload the workbook, preview it, and submit it for Owner review.",
      admin: "Waiting for the assigned Operator to upload and submit the workbook.",
    },
    PENDING_REVIEW: {
      owner: "Review the submitted workbook, then approve or reject it with a reason.",
      operator: "Waiting for Owner review. A replacement upload is available only after rejection.",
      admin: "Owner review is in progress; Administrator status changes are overrides, not Owner review.",
    },
    APPROVED: {
      owner: "Request is complete; no further action is required.",
      operator: "Request is complete; no further action is required.",
      admin: "Request is complete; no further action is required.",
    },
    REJECTED: {
      owner: "Waiting for the Operator to upload a revised workbook and resubmit.",
      operator: "Read the rejection note, upload a revised workbook, and resubmit it.",
      admin: "Waiting for the Operator to resubmit; an Administrator override is available if needed.",
    },
    CANCELLED: {
      owner: "Request is cancelled; no further action is expected.",
      operator: "Request is cancelled; no further action is expected.",
      admin: "Request is cancelled; no further action is expected.",
    },
  };
  return steps[status]?.[viewerRole]
    || "Check the request timeline or contact the request Owner for the next step.";
}
