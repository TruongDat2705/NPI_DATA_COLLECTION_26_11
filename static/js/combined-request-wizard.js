let combinedWizardStep = 1;

function combinedWizardError(step, payload) {
  if (step === 1 || step === 3) {
    if (!payload.processes?.length) return "Select at least one process.";
    if (payload.processes.some(process => process.hasDataRequirements !== false && !process.items.length)) {
      return "Each selected process needs at least one data item.";
    }
    if (payload.processes.some(process => process.items.some(item => !item.DataCode?.trim() || !item.DataName?.trim()))) {
      return "Every selected data item must have a Data Code and Name.";
    }
    if (payload.processes.some(process => process.hasProcessOperatorControl && !process.assignedOperatorUserIds?.length)) {
      return "Select at least one active Operator for each selected process.";
    }
  }
  if (step === 2 || step === 3) {
    if (!payload.assignedOperatorUserIds?.length) return "Select at least one active Operator.";
    if (!payload.build?.trim()) return "Select a build and enter the Other build name when needed.";
    if (!payload.priority) return "Select priority.";
    for (const cf of payload.customFieldDefs || []) {
      if (cf.required && !String(payload.extraFields?.[cf.code] || "").trim()) {
        return `Enter ${cf.label}.`;
      }
    }
  }
  return "";
}

function moveCombinedWizard(direction) {
  const payload = collectCombinedRequestPayload();
  const message = document.getElementById("combinedRequestMessage");
  const error = direction > 0 ? combinedWizardError(combinedWizardStep, payload) : "";
  if (error) {
    message.className = "system-message";
    message.textContent = error;
    message.tabIndex = -1;
    message.focus();
    return;
  }
  message.className = "";
  message.textContent = "";
  combinedWizardStep = Math.min(3, Math.max(1, combinedWizardStep + direction));
  [1, 2, 3].forEach(step => {
    document.getElementById(`combinedWizardStep${step}`).hidden = step !== combinedWizardStep;
    const indicator = document.querySelector(`[data-wizard-step="${step}"]`);
    if (step === combinedWizardStep) indicator.setAttribute("aria-current", "step");
    else indicator.removeAttribute("aria-current");
  });
  document.getElementById("combinedWizardPrevious").hidden = combinedWizardStep === 1;
  document.getElementById("combinedWizardNext").hidden = combinedWizardStep === 3;
  document.getElementById("combinedWizardSubmit").hidden = combinedWizardStep !== 3;
  document.getElementById("combinedWizardNext").textContent =
    combinedWizardStep === 1 ? "Next: Request details" : "Next: Review";
  if (combinedWizardStep === 2 && typeof syncCombinedDynamicRequestFields === "function") {
    syncCombinedDynamicRequestFields();
  }
  if (combinedWizardStep === 3) {
    const operators = activeOperators.filter(operator => payload.assignedOperatorUserIds.includes(Number(operator.user_id)));
    const showLaserscribe = typeof syncCombinedRequiresLaserscribe === "function"
      ? syncCombinedRequiresLaserscribe(payload.processes)
      : Boolean(payload.laserscribe);
    document.getElementById("combinedWizardReview").innerHTML = `
      <dl class="combined-review-details"><dt>Request</dt><dd>${E(payload.groupName || payload.productName)}</dd>
      <dt>Product</dt><dd>${E(payload.productCode)} · ${E(payload.productName)}</dd>
      <dt>Build</dt><dd>${E(payload.build)}</dd>
      <dt>Lot ID</dt><dd>${E(payload.lotId || "-")}</dd>
      <dt>Quantity</dt><dd>${E(payload.quantity || "-")}</dd>
      ${showLaserscribe ? `<dt>Laserscribe</dt><dd>${E(payload.laserscribe || "-")}</dd>` : ""}
      ${(payload.customFieldDefs || []).map(cf => `<dt>${E(cf.label)}</dt><dd>${E(payload.extraFields?.[cf.code] || "-")}</dd>`).join("")}
      <dt>Note</dt><dd>${E(payload.note || "-")}</dd></dl>
      <h4>${payload.processes.length} selected processes</h4>
      ${payload.processes.map(process => {
        const procOps = activeOperators
          .filter(operator => (process.assignedOperatorUserIds || []).includes(Number(operator.user_id)))
          .map(operator => operator.display_name || operator.username);
        return `<div class="combined-review-process"><strong>${E(process.processName)}</strong>
        <span>${process.items.length ? `${process.items.length} data items` : "No data requirements"} · ${process.requiresExcel ? "Excel workbook required" : "Manual completion"}${process.priority ? ` · Priority: ${E(process.priority)}` : ""}${procOps.length ? ` · Operators: ${E(procOps.join(", "))}` : ""}${process.dueDate ? ` · Due: ${E(process.dueDate)}` : ""}${process.templateLabels?.length ? ` · Templates: ${E(process.templateLabels.join(", "))}` : (process.templateProfileLabel ? ` · Form: ${E(process.templateProfileLabel)}` : "")}</span>
        ${process.processNote ? `<div class="muted" style="margin-top:4px">Note: ${E(process.processNote)}</div>` : ""}
        ${process.items.length ? `<ul>${process.items.map(item => `<li>${E(item.DataCode)} · ${E(item.DataName)}</li>`).join("")}</ul>` : ""}</div>`;
      }).join("")}`;
  }
  const heading = {1: "Process", 2: "Details", 3: "Review"}[combinedWizardStep];
  document.getElementById(`combinedWizard${heading}Title`).focus();
}
