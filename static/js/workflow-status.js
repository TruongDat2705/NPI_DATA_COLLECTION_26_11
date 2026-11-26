const REQUEST_STATUS_LABELS = {
  PENDING_REQUEST: "Waiting for Operator upload",
  ASSIGNED: "Assigned to Operator",
  PENDING_REVIEW: "Waiting for Owner review",
  APPROVED: "Approved",
  REJECTED: "Rejected — resubmission needed",
  CANCELLED: "Cancelled",
};

function workflowStatusLabel(status) {
  return REQUEST_STATUS_LABELS[status] || String(status || "Unknown").replaceAll("_", " ");
}

function workflowNextStep(status, viewerRole) {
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
