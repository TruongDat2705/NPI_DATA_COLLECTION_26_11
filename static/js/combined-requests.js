if (typeof loadActiveOperators !== "function") {
  globalThis.loadActiveOperators = async function loadActiveOperators() {
    const result = await fetchJson("/api/operators", {cache: "no-store"});
    activeOperators = result.operators || [];
    return activeOperators;
  };
}

const FIXED_TEMPLATE_PROFILE_LABELS = {
  CHIPPING_STANDARD: "Chipping Standard (Backside: Thickness only)",
  CHIPPING_BACKSIDE_LENGTH: "Chipping Extended (Backside: Thickness & Length)",
};

let combinedFixedTemplateCatalog = [...Object.entries(FIXED_TEMPLATE_PROFILE_LABELS)].map(
  ([code, label]) => ({code, label})
);
let currentCombinedHasSubmittedWorkbook = false;
var currentCombinedActiveSubmissionIds = globalThis.currentCombinedActiveSubmissionIds || {};

function getCombinedTemplateLabel(profileCode) {
  const code = String(profileCode || "").trim().toUpperCase();
  if (!code) return "";
  const match = combinedFixedTemplateCatalog.find(item => item.code === code);
  return match?.label || FIXED_TEMPLATE_PROFILE_LABELS[code] || code;
}

function combinedProcessAllowedProfiles(process) {
  const profiles = process?.ProcessGroup?.rules?.templateProfiles;
  return Array.isArray(profiles) ? profiles.filter(Boolean) : [];
}

function syncCombinedRequiresLaserscribe(selectedProcesses = null) {
  const list = Array.isArray(selectedProcesses)
    ? selectedProcesses
    : (productData?.processes || []).filter((_, idx) =>
        Boolean(document.querySelector(`.combined-process-check[data-process-index="${idx}"]`)?.checked)
      );
  return list.some(proc => {
    const code = String(proc?.ProcessCode || proc?.processCode || "").trim().toUpperCase();
    const matched = (productData?.processes || []).find(
      item => String(item.ProcessCode || "").trim().toUpperCase() === code
    );
    const rules = matched?.ProcessGroup?.rules || proc?.ProcessGroup?.rules || {};
    return Array.isArray(rules.extraRequestFields) && rules.extraRequestFields.includes("laserscribe");
  });
}

function getCombinedCustomFields(selectedProcesses = null) {
  const list = Array.isArray(selectedProcesses)
    ? selectedProcesses
    : (productData?.processes || []).filter((_, idx) =>
        Boolean(document.querySelector(`.combined-process-check[data-process-index="${idx}"]`)?.checked)
      );
  const byCode = new Map();
  list.forEach(proc => {
    const code = String(proc?.ProcessCode || proc?.processCode || "").trim().toUpperCase();
    const matched = (productData?.processes || []).find(
      item => String(item.ProcessCode || "").trim().toUpperCase() === code
    );
    const rules = matched?.ProcessGroup?.rules || proc?.ProcessGroup?.rules || {};
    (rules.customFields || []).forEach(cf => {
      const cfCode = String(cf?.code || "").trim().toLowerCase();
      if (!cfCode) return;
      if (!byCode.has(cfCode)) {
        byCode.set(cfCode, {
          code: cfCode,
          label: String(cf.label || cfCode),
          placeholder: String(cf.placeholder || ""),
          required: Boolean(cf.required),
        });
      } else {
        const existing = byCode.get(cfCode);
        existing.required = Boolean(existing.required || cf.required);
        if (!existing.placeholder && cf.placeholder) existing.placeholder = String(cf.placeholder);
      }
    });
  });
  return [...byCode.values()];
}

function syncCombinedDynamicRequestFields(preservedExtraValues = null) {
  const label = document.getElementById("combinedLaserscribeLabel");
  if (label) {
    const visible = syncCombinedRequiresLaserscribe();
    label.classList.toggle("hide", !visible);
  }
  const container = document.getElementById("combinedCustomExtraFields");
  if (!container) return;
  const currentValues = preservedExtraValues && typeof preservedExtraValues === "object"
    ? {...preservedExtraValues}
    : {};
  container.querySelectorAll("[data-custom-extra-code]").forEach(input => {
    const code = String(input.dataset.customExtraCode || "").trim().toLowerCase();
    if (code && !(code in currentValues)) {
      currentValues[code] = input.value;
    }
  });
  const fields = getCombinedCustomFields();
  container.innerHTML = fields.map(cf => `
    <label class="combined-custom-extra-field">
      <span>${E(cf.label)}${cf.required ? ' <span class="muted">*</span>' : ""}</span>
      <input type="text" data-custom-extra-code="${E(cf.code)}" maxlength="200"
        placeholder="${E(cf.placeholder || "")}" value="${E(currentValues[cf.code] ?? "")}">
    </label>
  `).join("");
}

function syncCombinedTemplateSelection(processIndex) {
  const process = productData?.processes?.[processIndex];
  const allChecks = [...document.querySelectorAll(`.combined-template-check[data-process-index="${processIndex}"]`)];
  const checked = allChecks.filter(el => el.checked);
  const status = document.querySelector(`.combined-template-status[data-process-index="${processIndex}"]`);
  const previewButton = document.querySelector(`.combined-template-preview-button[data-process-index="${processIndex}"]`);
  if (!process) return;
  if (status) {
    status.textContent = !allChecks.length
      ? ""
      : checked.length
        ? `${checked.length} form(s): ${checked.map(el => el.dataset.label || el.value).join(", ")}`
        : "No template selected";
  }
  if (previewButton) {
    previewButton.disabled = !checked.length && !previewButton.dataset.hasDefault;
  }
}

async function openCombinedRequestBuilder() {
  if (!productData?.product?.ProductCode) {
    alert("Select a Product first before creating a request.");
    return;
  }
  const canAddProcess = typeof role === "string" && (role === "owner" || role === "admin");
  const processes = Array.isArray(productData.processes) ? productData.processes : [];
  const builderRequest = ++workspaceListSequence;
  const builderProduct = productData;
  try {
    await loadActiveOperators();
  } catch (error) {
    if (builderRequest !== workspaceListSequence) return;
    alert("Unable to load Operator accounts: " + error.message);
    return;
  }
  if (builderRequest !== workspaceListSequence || productData !== builderProduct) return;
  document.getElementById("work").innerHTML = `
    <div id="combinedWizard" class="combined-wizard">
    <button type="button" onclick="returnToProcessList()">Back</button>
    <h2>Create Request</h2>
    <ol class="combined-wizard-steps" aria-label="Request creation steps">
      <li data-wizard-step="1" aria-current="step">1 · Processes &amp; data</li>
      <li data-wizard-step="2">2 · Request details</li>
      <li data-wizard-step="3">3 · Review &amp; create</li>
    </ol>
    <p class="muted">Draft stays on this page while you move between steps.</p>
    <section id="combinedWizardStep1" aria-labelledby="combinedWizardProcessTitle">
      <div class="actions" style="justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;margin-bottom:8px">
        <h3 id="combinedWizardProcessTitle" tabindex="-1" style="margin:0">Select processes and data</h3>
        ${canAddProcess ? `
          <button type="button" onclick="openAddProcessFromCombinedWizard()">+ Add Process / Step</button>
        ` : ""}
      </div>
    ${processes.length ? processes.map((process, processIndex) => {
      const allowedProfiles = combinedProcessAllowedProfiles(process);
      return `
      <section class="panel combined-process-panel">
        <div class="process-head combined-process-head"
          onclick="handleCombinedProcessHeaderClick(event, ${processIndex})">
          <input
            type="checkbox"
            class="combined-process-check"
            aria-label="Select all data for ${E(process.ProcessName)}"
            data-process-index="${processIndex}"
            onchange="toggleCombinedProcessItems(${processIndex}, this.checked); expandCombinedProcess(${processIndex})"
          >
          <button type="button" class="combined-process-toggle"
            aria-expanded="false"
            aria-controls="combined-process-body-${processIndex}">
            ${processIndex + 1}. ${E(process.ProcessName)}${process._temporary ? ' <span class="tag">Request only</span>' : ""}
          </button>
          ${canAddProcess ? `
            <span class="process-head-actions">
              <button type="button" onclick="event.stopPropagation(); editCombinedWizardProcess(${processIndex})">Edit</button>
              <button type="button" class="danger" onclick="event.stopPropagation(); removeCombinedWizardProcess(${processIndex})">Remove</button>
            </span>
          ` : ""}
        </div>
        <div id="combined-process-body-${processIndex}" class="body hide">
          <div class="combined-process-toolbar">
            <label class="process-excel-option">
              <input type="checkbox" class="combined-excel-required"
                data-process-index="${processIndex}">
              Excel file required
            </label>
            <div class="combined-template-selector" data-process-index="${processIndex}" hidden></div>
            <div class="combined-template-actions" data-process-index="${processIndex}" hidden>
              <span class="combined-template-status muted" data-process-index="${processIndex}"></span>
              <button type="button" class="combined-template-preview-button"
                data-process-index="${processIndex}"
                onclick="previewCombinedProcessTemplate(${processIndex})"
                disabled hidden>
                Preview Template
              </button>
            </div>
            ${canAddProcess ? `
              <span class="combined-template-add-wrap">
                <input type="file"
                  class="combined-template-upload-input"
                  data-process-index="${processIndex}"
                  multiple
                  accept=".xlsx,.xlsm"
                  hidden
                  onchange="uploadCombinedWizardProcessTemplate(${processIndex}, this)">
                <button type="button"
                  class="combined-template-add-btn"
                  onclick="event.stopPropagation(); this.previousElementSibling?.click()">+ Add Template</button>
              </span>
            ` : ""}
          </div>
          <div class="wrap"><table class="combined-data-table">
            <colgroup>
              <col class="col-include"><col class="col-code"><col class="col-name"><col class="col-sample">
              <col class="col-spec"><col class="col-spec"><col class="col-spec"><col class="col-expected">
              <col class="col-unit"><col class="col-actions">
            </colgroup>
            <thead><tr><th>Include</th><th>Data Code</th><th>Data Name</th><th>Sample Size</th><th>LSL</th><th>Target</th><th>USL</th><th>Expected Value</th><th>Unit</th><th></th></tr></thead>
            <tbody id="combined-data-${processIndex}">${
              (process.DataCollection || []).map((item, itemIndex) =>
                combinedDataRow(item, processIndex, itemIndex)
              ).join("")
            }</tbody>
          </table></div>
          <button type="button" onclick="addCombinedCustomItem(${processIndex})">Add custom Data</button>
          <div class="combined-process-meta-fields">
            <div class="combined-process-meta-left">
              <div class="combined-process-due-priority">
                <label class="combined-process-due-field">
                  Due Date (optional)
                  <input type="date" class="combined-process-due-date" data-process-index="${processIndex}">
                </label>
                <label class="combined-process-priority-field">
                  Priority
                  <select class="combined-process-priority" data-process-index="${processIndex}">
                    <option value="High">High</option>
                    <option value="Medium" selected>Medium</option>
                    <option value="Low">Low</option>
                  </select>
                </label>
              </div>
              <fieldset class="operator-checkbox-field combined-process-operators-field">
                <legend>Assigned Operators</legend>
                <div class="operator-checkbox-list">
                  ${activeOperators.map(operator => `
                    <label>
                      <input type="checkbox" class="combined-operator-check"
                        data-process-operator="1" data-process-index="${processIndex}" value="${Number(operator.user_id)}">
                      <span>${E(operator.display_name) || E(operator.username)}</span>
                    </label>
                  `).join("")}
                </div>
              </fieldset>
            </div>
            <label class="combined-process-note-field">
              Process Note (optional)
              <textarea class="combined-process-note" data-process-index="${processIndex}" rows="6" maxlength="1000"
                placeholder="Optional note or instruction for this process"></textarea>
            </label>
          </div>
        </div>
      </section>
    `;
    }).join("") : `
      <p class="muted">No processes configured for this Product yet.${canAddProcess ? ' Use "+ Add Process / Step" to add one.' : ""}</p>
    `}
    </section>
    <section id="combinedWizardStep2" hidden aria-labelledby="combinedWizardDetailsTitle">
    <h3 id="combinedWizardDetailsTitle" tabindex="-1">${E(productData.product.ProductName)} · Request details</h3>
    <div class="form-grid">
      <label>Request Name<input id="combinedGroupName" maxlength="120"></label>
      <label>Lot ID<input id="combinedLot" maxlength="120"></label>
      <label>Quantity<input id="combinedQty" maxlength="120"></label>
      <label id="combinedLaserscribeLabel" class="hide">Laserscribe<input id="combinedLaserscribe" maxlength="120" placeholder="Enter wafer laserscribe ID"></label>
      <div id="combinedCustomExtraFields" style="display:contents"></div>
      <label>Build<select id="combinedBuild" onchange="toggleCombinedOtherBuild(this.value)">
        <option value="">Select a Build</option>
        <option>Qual</option><option>LAR</option><option>PcZ</option>
        <option>Engineering Build</option><option>DOE</option><option>Other</option>
      </select></label>
      <label id="combinedOtherBuildLabel" class="hide">Other Build<input id="combinedOtherBuild" maxlength="80"></label>
      <label>Note<textarea id="combinedNote" maxlength="2000"></textarea></label>
    </div>
    </section>
    <section id="combinedWizardStep3" hidden aria-labelledby="combinedWizardReviewTitle">
      <h3 id="combinedWizardReviewTitle" tabindex="-1">Review before creating</h3><div id="combinedWizardReview"></div>
    </section>
    <div id="combinedRequestMessage" role="alert" aria-live="assertive"></div>
    <footer class="combined-wizard-footer">
      <button id="combinedWizardPrevious" type="button" hidden onclick="moveCombinedWizard(-1)">Previous step</button>
      <button id="combinedWizardNext" class="primary" type="button" onclick="moveCombinedWizard(1)">Next: Request details</button>
      <button id="combinedWizardSubmit" class="primary" type="button" hidden onclick="submitCombinedRequest()">Create Request</button>
    </footer></div>
  `;
  combinedWizardStep = 1;
  document.querySelectorAll("#work .combined-process-panel").forEach((panel, processIndex) => {
    panel.querySelectorAll(".combined-item-check").forEach(input =>
      input.addEventListener("change", () => {
        syncCombinedProcessSelection(processIndex);
        syncCombinedDynamicRequestFields();
      })
    );
  });
  syncCombinedDynamicRequestFields();
  void loadCombinedTemplateAvailability();
}

function openAddProcessFromCombinedWizard() {
  const productCode = productData?.product?.ProductCode;
  if (!productCode || typeof openAddProcessDialog !== "function") return;
  const existingCodes = (productData.processes || []).map(p => p.ProcessCode);
  openAddProcessDialog(productCode, {
    temporary: true,
    nextOrder: (productData.processes || []).length + 1,
    existingCodes,
    onTemporarySubmit: tempProc => applyCombinedWizardProcessChange("add", tempProc),
  });
}

function editCombinedWizardProcess(processIndex) {
  const productCode = productData?.product?.ProductCode;
  const targetProc = productData?.processes?.[processIndex];
  if (!productCode || !targetProc || typeof openEditProcessDialog !== "function") return;
  const existingCodes = (productData.processes || []).map(p => p.ProcessCode);
  openEditProcessDialog(
    productCode,
    {
      ...targetProc,
      ProcessOrder: Number(targetProc.ProcessOrder || processIndex + 1),
    },
    {
      temporary: true,
      existingCodes,
      onTemporarySubmit: updated => applyCombinedWizardProcessChange("edit", updated, processIndex),
    }
  );
}

function removeCombinedWizardProcess(processIndex) {
  const targetProc = productData?.processes?.[processIndex];
  if (!targetProc) return;
  const label = targetProc.ProcessName || targetProc.ProcessCode || "process";
  const confirmed = typeof confirm === "function"
    ? confirm(`Remove "${label}" from this Request? (Does not change Data Requirements)`)
    : true;
  if (!confirmed) return;
  return applyCombinedWizardProcessChange("remove", targetProc, processIndex);
}

async function applyCombinedWizardProcessChange(mode, changedProcess = null, targetIndex = -1) {
  const productCode = productData?.product?.ProductCode;
  if (!productCode) return;

  // Snapshot existing selections and Step 2 details before updating in-memory draft processes
  const savedProcesses = new Map();
  (productData.processes || []).forEach((proc, idx) => {
    const code = String(proc?.ProcessCode || "").trim().toUpperCase();
    const processChecked = Boolean(
      document.querySelector(`.combined-process-check[data-process-index="${idx}"]`)?.checked
    );
    const requiresExcel = Boolean(
      document.querySelector(`.combined-excel-required[data-process-index="${idx}"]`)?.checked
    );
    const selectedTemplateIds = [
      ...document.querySelectorAll(`.combined-template-check[data-process-index="${idx}"]:checked`),
    ].map(el => String(el.value || "").trim()).filter(Boolean);
    const checkedCodes = new Set();
    document.querySelectorAll(`.combined-item-check[data-process-index="${idx}"]:checked`).forEach(input => {
      const row = input.closest(".combined-data-row");
      const codeField = row?.querySelector('[data-field="DataCode"]');
      const itemCode = String(codeField?.value || "").trim().toUpperCase();
      if (itemCode) checkedCodes.add(itemCode);
    });
    const processDueDate = document.querySelector(`.combined-process-due-date[data-process-index="${idx}"]`)?.value || "";
    const processPriority = document.querySelector(`.combined-process-priority[data-process-index="${idx}"]`)?.value || "Medium";
    const processNote = document.querySelector(`.combined-process-note[data-process-index="${idx}"]`)?.value || "";
    const processOperatorIds = new Set(
      [...document.querySelectorAll(`.combined-operator-check[data-process-index="${idx}"]:checked`)].map(el => String(el.value))
    );
    if (code && (processChecked || requiresExcel || selectedTemplateIds.length || checkedCodes.size || processNote || processDueDate || processPriority !== "Medium" || processOperatorIds.size)) {
      savedProcesses.set(code, {processChecked, requiresExcel, selectedTemplateIds, checkedCodes, processNote, processDueDate, processPriority, processOperatorIds});
    }
  });
  const step2Snapshot = {
    groupName: document.getElementById("combinedGroupName")?.value || "",
    lotId: document.getElementById("combinedLot")?.value || "",
    quantity: document.getElementById("combinedQty")?.value || "",
    laserscribe: document.getElementById("combinedLaserscribe")?.value || "",
    extraFields: Object.fromEntries(
      [...document.querySelectorAll("#combinedCustomExtraFields [data-custom-extra-code]")]
        .map(el => [String(el.dataset.customExtraCode || "").trim().toLowerCase(), el.value || ""])
        .filter(([code]) => Boolean(code))
    ),
    build: document.getElementById("combinedBuild")?.value || "",
    otherBuild: document.getElementById("combinedOtherBuild")?.value || "",
    note: document.getElementById("combinedNote")?.value || "",
  };

  const nextProcesses = [...(productData.processes || [])];
  let renamedFromCode = "";
  if (mode === "add" && changedProcess) {
    nextProcesses.push(changedProcess);
  } else if (mode === "edit" && changedProcess && targetIndex >= 0 && targetIndex < nextProcesses.length) {
    renamedFromCode = String(nextProcesses[targetIndex]?.ProcessCode || "").trim().toUpperCase();
    nextProcesses[targetIndex] = {
      ...nextProcesses[targetIndex],
      ProcessCode: changedProcess.ProcessCode,
      ProcessName: changedProcess.ProcessName,
      ProcessOrder: changedProcess.ProcessOrder,
    };
  } else if (mode === "remove" && targetIndex >= 0 && targetIndex < nextProcesses.length) {
    const removedCode = String(nextProcesses[targetIndex]?.ProcessCode || "").trim().toUpperCase();
    savedProcesses.delete(removedCode);
    nextProcesses.splice(targetIndex, 1);
  }
  nextProcesses.sort((a, b) => Number(a.ProcessOrder || 9999) - Number(b.ProcessOrder || 9999));
  productData = {...productData, processes: nextProcesses};

  if (mode === "edit" && renamedFromCode) {
    const nextCode = String(changedProcess?.ProcessCode || "").trim().toUpperCase();
    if (renamedFromCode !== nextCode && savedProcesses.has(renamedFromCode)) {
      savedProcesses.set(nextCode, savedProcesses.get(renamedFromCode));
      savedProcesses.delete(renamedFromCode);
    }
  }

  await openCombinedRequestBuilder();

  const addedCode = mode === "add"
    ? String(changedProcess?.ProcessCode || changedProcess?.processCode || "").trim().toUpperCase()
    : "";
  (productData.processes || []).forEach((proc, idx) => {
    const code = String(proc?.ProcessCode || "").trim().toUpperCase();
    const saved = savedProcesses.get(code);
    const processCheck = document.querySelector(`.combined-process-check[data-process-index="${idx}"]`);
    const excelCheck = document.querySelector(`.combined-excel-required[data-process-index="${idx}"]`);
    if (saved) {
      if (excelCheck) excelCheck.checked = saved.requiresExcel;
      if (Array.isArray(saved.selectedTemplateIds) && saved.selectedTemplateIds.length) {
        const idSet = new Set(saved.selectedTemplateIds);
        document.querySelectorAll(`.combined-template-check[data-process-index="${idx}"]`).forEach(el => {
          el.checked = idSet.has(String(el.value || "").trim());
        });
        syncCombinedTemplateSelection(idx);
      }
      if (saved.checkedCodes.size) {
        document.querySelectorAll(`.combined-item-check[data-process-index="${idx}"]`).forEach(input => {
          const row = input.closest(".combined-data-row");
          const itemCode = String(row?.querySelector('[data-field="DataCode"]')?.value || "").trim().toUpperCase();
          input.checked = saved.checkedCodes.has(itemCode);
        });
      }
      if (saved.processDueDate) {
        const dueField = document.querySelector(`.combined-process-due-date[data-process-index="${idx}"]`);
        if (dueField) dueField.value = saved.processDueDate;
      }
      if (saved.processPriority) {
        const prioField = document.querySelector(`.combined-process-priority[data-process-index="${idx}"]`);
        if (prioField) prioField.value = saved.processPriority;
      }
      if (saved.processNote) {
        const noteField = document.querySelector(`.combined-process-note[data-process-index="${idx}"]`);
        if (noteField) noteField.value = saved.processNote;
      }
      if (saved.processOperatorIds?.size) {
        document.querySelectorAll(`.combined-operator-check[data-process-index="${idx}"]`).forEach(input => {
          input.checked = saved.processOperatorIds.has(String(input.value));
        });
      }
      if (processCheck) processCheck.checked = saved.processChecked;
    } else if (addedCode && code === addedCode) {
      if (processCheck) processCheck.checked = true;
      if (excelCheck && Array.isArray(proc._preselectedTemplateIds) && proc._preselectedTemplateIds.length) {
        excelCheck.checked = true;
      }
      toggleCombinedProcessItems(idx, true);
      expandCombinedProcess(idx);
    }
  });

  const restoreValue = (id, value) => {
    const el = document.getElementById(id);
    if (el && value) el.value = value;
  };
  restoreValue("combinedGroupName", step2Snapshot.groupName);
  restoreValue("combinedLot", step2Snapshot.lotId);
  restoreValue("combinedQty", step2Snapshot.quantity);
  restoreValue("combinedLaserscribe", step2Snapshot.laserscribe);
  restoreValue("combinedBuild", step2Snapshot.build);
  restoreValue("combinedOtherBuild", step2Snapshot.otherBuild);
  toggleCombinedOtherBuild(step2Snapshot.build);
  restoreValue("combinedNote", step2Snapshot.note);
  syncCombinedDynamicRequestFields(step2Snapshot.extraFields);
}

function resizeCombinedDataField(field) {
  if (!field) return;
  field.title = field.value;
  field.style.height = "auto";
  if (field.scrollHeight > 0) {
    const border = (field.offsetHeight || 0) - (field.clientHeight || 0);
    field.style.height = `${field.scrollHeight + Math.max(0, border)}px`;
  }
}

function resizeCombinedDataFields(container) {
  container?.querySelectorAll?.(".combined-data-field").forEach(resizeCombinedDataField);
}

function removeCombinedCustomRow(button, processIndex) {
  button.closest(".combined-data-row")?.remove();
  syncCombinedProcessSelection(processIndex);
}

function combinedDataRow(item, processIndex, itemIndex, custom = false) {
  const safeProcessIndex = Number(processIndex);
  const safeItemIndex = Number(itemIndex);
  const field = (name, value) => {
    const editable = custom || !["DataCode", "DataName"].includes(name);
    const text = String(value ?? "");
    return `<textarea rows="1" class="combined-data-field" data-field="${name}"${editable ? " data-editable" : ""} maxlength="200" title="${E(text)}" oninput="resizeCombinedDataField(this)" onkeydown="if(event.key==='Enter')event.preventDefault()"${custom ? "" : " readonly"}>${E(text)}</textarea>`;
  };
  return `<tr class="combined-data-row" data-process-index="${safeProcessIndex}" data-index="${safeItemIndex}" data-custom="${Boolean(custom)}">
    <td><input type="checkbox" class="combined-item-check" data-process-index="${safeProcessIndex}" data-index="${safeItemIndex}"${custom ? " checked" : ""}></td>
    <td>${field("DataCode", item.DataCode)}</td><td>${field("DataName", item.DataName)}</td>
    <td>${field("SampleSize", item.SampleSize)}</td><td>${field("LSL", item.LSL)}</td>
    <td>${field("Target", item.Target)}</td><td>${field("USL", item.USL)}</td>
    <td>${field("ExpectedValue", item.ExpectedValue)}</td><td>${field("StandardUnit", item.StandardUnit)}</td>
    <td class="combined-data-actions">
      <button type="button" onclick="event.stopPropagation();toggleCombinedDataEdit(this)">${custom ? "Done" : "Edit"}</button>
      ${custom ? `<button type="button" class="danger" onclick="event.stopPropagation();removeCombinedCustomRow(this, ${safeProcessIndex})">Remove</button>` : ""}
    </td>
  </tr>`;
}

function toggleCombinedDataEdit(button, action = "toggle") {
  const row = button.closest(".combined-data-row");
  if (!row) return;
  const fields = [...row.querySelectorAll("[data-editable]")];
  const custom = row.dataset.custom === "true";
  const cancelButton = row.querySelector(".combined-data-cancel");
  const isEditing = fields.some(field => !field.readOnly);

  if (action === "cancel") {
    fields.forEach(field => {
      field.value = field.dataset.originalValue ?? field.value;
      field.readOnly = true;
      delete field.dataset.originalValue;
      field.scrollTop = 0;
      resizeCombinedDataField(field);
    });
    cancelButton?.remove();
    button.textContent = "Edit";
    return;
  }
  if (isEditing) {
    fields.forEach(field => {
      const value = field.value;
      field.defaultValue = value;
      field.value = value;
      field.readOnly = true;
      delete field.dataset.originalValue;
      field.scrollTop = 0;
      resizeCombinedDataField(field);
    });
    cancelButton?.remove();
    button.textContent = "Edit";
    return;
  }

  fields.forEach(field => {
    field.dataset.originalValue = field.value;
    field.readOnly = false;
  });
  button.textContent = "Save";
  if (!custom && !cancelButton) {
    const cancel = document.createElement("button");
    cancel.type = "button";
    cancel.className = "combined-data-cancel";
    cancel.textContent = "Cancel";
    cancel.addEventListener("click", () =>
      toggleCombinedDataEdit(button, "cancel")
    );
    button.after(cancel);
  }
}

function addCombinedCustomItem(processIndex) {
  const body = document.getElementById(`combined-data-${processIndex}`);
  if (!body) return;
  body.insertAdjacentHTML("beforeend", combinedDataRow({
    DataCode: "", DataName: "", SampleSize: "",
    LSL: "", Target: "", USL: "", ExpectedValue: "", StandardUnit: "",
  }, processIndex, -1, true));
  resizeCombinedDataFields(body.lastElementChild);
  const checkbox = body.lastElementChild.querySelector(".combined-item-check");
  checkbox.addEventListener("change", () =>
    syncCombinedProcessSelection(processIndex)
  );
  syncCombinedProcessSelection(processIndex);
}

function syncCombinedProcessSelection(processIndex) {
  const selected = document.querySelectorAll(
    `.combined-item-check[data-process-index="${processIndex}"]:checked`
  ).length;
  const processCheck = document.querySelector(
    `.combined-process-check[data-process-index="${processIndex}"]`
  );
  if (!processCheck) return;
  const hasRequirements = Boolean(
    productData?.processes?.[processIndex]?.DataCollection?.length
  );
  if (selected > 0) {
    processCheck.checked = true;
  } else if (hasRequirements) {
    processCheck.checked = false;
  }
  syncCombinedDynamicRequestFields();
}

function toggleCombinedOtherBuild(value) {
  document.getElementById("combinedOtherBuildLabel")
    ?.classList.toggle("hide", value !== "Other");
}

function toggleCombinedProcess(processIndex) {
  const body = document.getElementById(
    `combined-process-body-${processIndex}`
  );
  if (!body) return;
  const isExpanded = body.classList.toggle("hide") === false;
  if (isExpanded) resizeCombinedDataFields(body);
  const button = document.querySelector(
    `.combined-process-toggle[aria-controls="combined-process-body-${processIndex}"]`
  );
  button?.setAttribute("aria-expanded", String(isExpanded));
}

function handleCombinedProcessHeaderClick(event, processIndex) {
  if (event.target.closest(".combined-process-check")) return;
  toggleCombinedProcess(processIndex);
}

function expandCombinedProcess(processIndex) {
  const body = document.getElementById(
    `combined-process-body-${processIndex}`
  );
  if (!body) return;
  body.classList.remove("hide");
  resizeCombinedDataFields(body);
  document.querySelector(
    `.combined-process-toggle[aria-controls="combined-process-body-${processIndex}"]`
  )?.setAttribute("aria-expanded", "true");
}

function toggleCombinedProcessItems(processIndex, checked) {
  document.querySelectorAll(
    `.combined-item-check[data-process-index="${processIndex}"]`
  ).forEach(input => {
    input.checked = checked;
  });
  const processCheck = document.querySelector(
    `.combined-process-check[data-process-index="${processIndex}"]`
  );
  if (processCheck) {
    processCheck.checked = checked;
  }
  syncCombinedDynamicRequestFields();
}

function showRequestCreatedDialog(groupId) {
  const dialog = document.createElement("dialog");
  dialog.className = "request-created-dialog";

  const heading = document.createElement("h2");
  heading.textContent = "Request created successfully";
  const message = document.createElement("p");
  message.textContent = `Request ID: ${groupId}`;
  const closeButton = document.createElement("button");
  closeButton.type = "button";
  closeButton.className = "primary";
  closeButton.textContent = "Done";

  closeButton.addEventListener("click", () => dialog.close());
  dialog.addEventListener("close", () => {
    dialog.remove();
    ownerCreate(findOwnerCreateButton());
  });
  dialog.append(heading, message, closeButton);
  document.body.appendChild(dialog);
  dialog.showModal();
}

function collectCombinedProcessItems(processIndex) {
  const process = productData?.processes?.[processIndex];
  if (!process) return [];
  return [...document.querySelectorAll(
    `.combined-item-check[data-process-index="${processIndex}"]:checked`
  )].map(input => {
    const row = input.closest(".combined-data-row");
    const custom = row.dataset.custom === "true";
    const item = custom
      ? {DataType: "Custom", SampleLevel: "", Revision: ""}
      : {...process.DataCollection[Number(row.dataset.index)]};
    row.querySelectorAll("[data-field]").forEach(field => {
      item[field.dataset.field] = field.value.trim();
    });
    return item;
  });
}

async function loadCombinedTemplateAvailability() {
  if (typeof fetchJson !== "function" || !productData?.product?.ProductCode) return;
  const productCode = String(productData.product.ProductCode).trim().toLowerCase();
  try {
    const data = await fetchJson("/api/admin/process-templates", {cache: "no-store"});
    if (Array.isArray(data?.fixedProfiles) && data.fixedProfiles.length) {
      combinedFixedTemplateCatalog = data.fixedProfiles;
    }
    const templates = Array.isArray(data?.templates) ? data.templates : [];
    const byProcess = new Map();
    templates
      .filter(item => String(item.productCode || "").trim().toLowerCase() === productCode)
      .forEach(item => {
        const key = String(item.processCode || "").trim().toLowerCase();
        if (!byProcess.has(key)) byProcess.set(key, []);
        byProcess.get(key).push(item);
      });
    (productData.processes || []).forEach((process, processIndex) => {
      const processCode = String(process.ProcessCode || "").trim().toLowerCase();
      const uploadedList = byProcess.get(processCode) || [];
      const selector = document.querySelector(
        `.combined-template-selector[data-process-index="${processIndex}"]`
      );
      if (selector) {
        const previouslyChecked = new Set(
          [...selector.querySelectorAll(`.combined-template-check[data-process-index="${processIndex}"]:checked`)]
            .map(el => String(el.value || "").trim())
        );
        if (Array.isArray(process._preselectedTemplateIds) && process._preselectedTemplateIds.length) {
          process._preselectedTemplateIds.forEach(id => {
            const clean = String(id || "").trim();
            if (clean) previouslyChecked.add(clean);
          });
          delete process._preselectedTemplateIds;
        }
        const uploadedItems = uploadedList.map((tpl, idx) => {
          const tid = String(tpl.templateId || "LEGACY");
          const label = tpl.templateName || tpl.fileName || tid;
          const isChecked = previouslyChecked.size
            ? previouslyChecked.has(tid)
            : idx === 0;
          return `
            <label class="combined-template-option">
              <input type="checkbox"
                class="combined-template-check"
                data-process-index="${processIndex}"
                data-kind="uploaded"
                data-label="${E(label)}"
                value="${E(tid)}"${isChecked ? " checked" : ""}
                onchange="syncCombinedTemplateSelection(${processIndex})">
              <span>${E(label)} <small class="muted">(${E(tpl.fileName)})</small></span>
              <button type="button" class="combined-template-mini-preview"
                onclick="event.stopPropagation();previewCombinedProcessTemplate(${processIndex}, '', ${J(tid)})">Preview</button>
              ${typeof role === "string" && (role === "owner" || role === "admin") ? `
                <button type="button" class="danger combined-template-mini-delete"
                  onclick="event.stopPropagation();event.preventDefault();deleteCombinedWizardProcessTemplate(${processIndex}, ${J(tid)}, ${J(label)})">Delete</button>
              ` : ""}
            </label>
          `;
        });
        const combinedMarkup = uploadedItems.join("");
        selector.innerHTML = combinedMarkup
          ? `<div class="combined-template-checkbox-list">${combinedMarkup}</div>`
          : "";
      }
      const hasTemplates = uploadedList.length > 0;
      if (selector) selector.hidden = !hasTemplates;
      const actionsWrap = document.querySelector(
        `.combined-template-actions[data-process-index="${processIndex}"]`
      );
      if (actionsWrap) actionsWrap.hidden = !hasTemplates;
      const previewButton = document.querySelector(
        `.combined-template-preview-button[data-process-index="${processIndex}"]`
      );
      if (previewButton) {
        previewButton.dataset.hasDefault = hasTemplates ? "1" : "";
        previewButton.disabled = !hasTemplates;
        previewButton.hidden = hasTemplates;
      }
      syncCombinedTemplateSelection(processIndex);
    });
  } catch (error) {
    console.error("Unable to load process template availability.", error);
  }
}

async function uploadCombinedWizardProcessTemplate(processIndex, input) {
  const process = productData?.processes?.[processIndex];
  const productCode = productData?.product?.ProductCode;
  const files = [...(input?.files || [])];
  if (!process || !productCode || !files.length) return;
  for (const file of files) {
    if (!/\.(xlsx|xlsm)$/i.test(String(file.name || ""))) {
      alert("Only .xlsx and .xlsm files are supported.");
      input.value = "";
      return;
    }
  }
  const formData = new FormData();
  formData.append("productCode", productCode);
  formData.append("processCode", process.ProcessCode);
  formData.append("multi", "1");
  files.forEach(file => formData.append("files", file));
  try {
    const result = await fetchJson("/api/admin/process-templates", {
      method: "POST",
      body: formData,
    });
    const newIds = (Array.isArray(result?.templates) ? result.templates : [])
      .map(tpl => String(tpl.templateId || "").trim())
      .filter(Boolean);
    const existingChecked = [
      ...document.querySelectorAll(`.combined-template-check[data-process-index="${processIndex}"]:checked`),
    ].map(el => String(el.value || "").trim()).filter(Boolean);
    process._preselectedTemplateIds = [...new Set([...existingChecked, ...newIds])];
    const excelCheck = document.querySelector(`.combined-excel-required[data-process-index="${processIndex}"]`);
    if (excelCheck) excelCheck.checked = true;
    const processCheck = document.querySelector(`.combined-process-check[data-process-index="${processIndex}"]`);
    if (processCheck) processCheck.checked = true;
    await loadCombinedTemplateAvailability();
  } catch (error) {
    alert(error.message || "Unable to upload process template.");
  } finally {
    if (input) input.value = "";
  }
}

async function deleteCombinedWizardProcessTemplate(processIndex, templateId, templateLabel = "") {
  const process = productData?.processes?.[processIndex];
  const productCode = productData?.product?.ProductCode;
  const cleanTid = String(templateId || "").trim();
  if (!process || !productCode || !cleanTid) return;
  const label = templateLabel || cleanTid;
  const procLabel = process.ProcessName || process.ProcessCode || "process";
  const confirmed = typeof confirm === "function"
    ? confirm(`Delete template "${label}" from "${procLabel}"?`)
    : true;
  if (!confirmed) return;
  try {
    await fetchJson(
      `/api/admin/process-templates/${encodeURIComponent(productCode)}/${encodeURIComponent(process.ProcessCode)}/${encodeURIComponent(cleanTid)}`,
      {method: "DELETE"}
    );
    const remainingChecked = [
      ...document.querySelectorAll(`.combined-template-check[data-process-index="${processIndex}"]:checked`),
    ].map(el => String(el.value || "").trim()).filter(id => id && id !== cleanTid);
    if (remainingChecked.length) {
      process._preselectedTemplateIds = remainingChecked;
    } else {
      delete process._preselectedTemplateIds;
    }
    await loadCombinedTemplateAvailability();
  } catch (error) {
    alert(error.message || "Unable to delete process template.");
  }
}

function previewCombinedProcessTemplate(processIndex, explicitProfile = null, explicitTemplateId = null) {
  const process = productData?.processes?.[processIndex];
  const productCode = productData?.product?.ProductCode;
  if (!process || !productCode || typeof openProcessTemplatePreview !== "function") return;
  let templateProfile = explicitProfile !== null ? String(explicitProfile || "").trim().toUpperCase() : "";
  let templateId = explicitTemplateId !== null ? String(explicitTemplateId || "").trim() : "";
  if (explicitProfile === null && explicitTemplateId === null) {
    const firstChecked = document.querySelector(`.combined-template-check[data-process-index="${processIndex}"]:checked`);
    if (firstChecked?.dataset.kind === "uploaded") {
      templateId = String(firstChecked.value || "").trim();
    } else if (firstChecked) {
      templateProfile = String(firstChecked.value || "").trim().toUpperCase();
    }
  }
  openProcessTemplatePreview({
    productCode,
    processCode: process.ProcessCode,
    processName: process.ProcessName,
    templateProfile,
    templateId,
    draftItems: collectCombinedProcessItems(processIndex),
  });
}

function collectCombinedRequestPayload() {
  const legacyOperatorIds = [...document.querySelectorAll(
    ".combined-operator-check:checked"
  )]
    .filter(input => !input.dataset?.processOperator && input.dataset?.processIndex === undefined)
    .map(input => Number(input.value))
    .filter(Number.isInteger);
  const legacyPriority = document.getElementById("combinedPriority")?.value || "";
  const selectedBuild = document.getElementById("combinedBuild")?.value;
  const build = selectedBuild === "Other"
    ? document.getElementById("combinedOtherBuild")?.value.trim()
    : selectedBuild;
  const unionOperatorIds = [];
  const unionOperatorSet = new Set();
  const processes = productData.processes.map((process, processIndex) => {
    const processCheck = document.querySelector(
      `.combined-process-check[data-process-index="${processIndex}"]`
    );
    const items = collectCombinedProcessItems(processIndex);
    if (!processCheck?.checked) return null;
    const checkedTemplates = [
      ...document.querySelectorAll(`.combined-template-check[data-process-index="${processIndex}"]:checked`),
    ];
    const templateIds = checkedTemplates.map(el => String(el.value || "").trim()).filter(Boolean);
    const templateLabels = checkedTemplates.map(el => String(el.dataset.label || el.value || "").trim()).filter(Boolean);
    const firstFixed = checkedTemplates.find(el => el.dataset.kind === "fixed");
    const templateProfile = String(firstFixed?.value || "").trim().toUpperCase();
    const processDueDate = document.querySelector(
      `.combined-process-due-date[data-process-index="${processIndex}"]`
    )?.value?.trim() || "";
    const processPriorityEl = document.querySelector(
      `.combined-process-priority[data-process-index="${processIndex}"]`
    );
    const processPriority = processPriorityEl?.value || legacyPriority || "Medium";
    const hasProcessOpDom = Boolean(
      document.querySelector?.(`.combined-operator-check[data-process-index="${processIndex}"]`)
    );
    const processOpInputs = [
      ...document.querySelectorAll(`.combined-operator-check[data-process-index="${processIndex}"]:checked`),
    ];
    const processOperatorIds = hasProcessOpDom
      ? processOpInputs.map(input => Number(input.value)).filter(Number.isInteger)
      : (processOpInputs.length
          ? processOpInputs.map(input => Number(input.value)).filter(Number.isInteger)
          : legacyOperatorIds);
    processOperatorIds.forEach(oid => {
      if (!unionOperatorSet.has(oid)) {
        unionOperatorSet.add(oid);
        unionOperatorIds.push(oid);
      }
    });
    const processNote = document.querySelector(
      `.combined-process-note[data-process-index="${processIndex}"]`
    )?.value?.trim() || "";
    return {
      processCode: process.ProcessCode,
      processName: process.ProcessName,
      ProcessGroup: process.ProcessGroup,
      templateProfile: templateProfile || undefined,
      templateIds,
      templateLabels,
      templateProfileLabel: templateProfile ? getCombinedTemplateLabel(templateProfile) : "",
      requiresExcel: Boolean(document.querySelector(
        `.combined-excel-required[data-process-index="${processIndex}"]`
      )?.checked),
      hasDataRequirements: Boolean(process.DataCollection?.length),
      hasProcessOperatorControl: hasProcessOpDom,
      dueDate: processDueDate,
      priority: processPriority,
      assignedOperatorUserIds: processOperatorIds,
      processNote,
      items,
    };
  }).filter(Boolean);
  const priorityRank = {High: 0, Medium: 1, Low: 2};
  const derivedPriority = processes.length
    ? processes.map(p => p.priority).filter(p => p in priorityRank).sort((a, b) => priorityRank[a] - priorityRank[b])[0] || legacyPriority
    : legacyPriority;
  const operatorIds = unionOperatorIds.length ? unionOperatorIds : legacyOperatorIds;
  const processDueDates = processes.map(p => p.dueDate).filter(Boolean).sort();
  const dueDate = processDueDates[0] || document.getElementById("combinedDate")?.value || "";
  const showLaserscribe = syncCombinedRequiresLaserscribe(processes);
  const laserscribe = showLaserscribe
    ? (document.getElementById("combinedLaserscribe")?.value.trim() || "")
    : "";
  const customFieldDefs = getCombinedCustomFields(processes);
  const extraFields = {};
  customFieldDefs.forEach(cf => {
    const val = document.querySelector(
      `#combinedCustomExtraFields [data-custom-extra-code="${cf.code}"]`
    )?.value.trim() || "";
    if (val) extraFields[cf.code] = val;
  });
  return {
    packageCode: productData.package.PackageCode, productCode: productData.product.ProductCode,
    productName: productData.product.ProductName,
    groupName: document.getElementById("combinedGroupName")?.value.trim(),
    build, priority: derivedPriority,
    assignedOperatorUserIds: operatorIds,
    lotId: document.getElementById("combinedLot")?.value.trim(),
    quantity: document.getElementById("combinedQty")?.value.trim(),
    laserscribe,
    extraFields,
    customFieldDefs,
    dueDate,
    note: document.getElementById("combinedNote")?.value.trim(), processes,
  };
}

async function submitCombinedRequest() {
  const submitButton = document.querySelector('#work button[onclick="submitCombinedRequest()"]');
  if (submitButton?.disabled) return;
  const payload = collectCombinedRequestPayload();
  const error = combinedWizardError(3, payload);
  if (error) {
    const message = document.getElementById("combinedRequestMessage");
    message.className = "system-message"; message.textContent = error;
    return;
  }
  if (submitButton) {
    submitButton.disabled = true;
    submitButton.textContent = "Submitting...";
  }
  const previousButton = document.getElementById("combinedWizardPrevious");
  if (previousButton) previousButton.disabled = true;
  const requestPayload = {
    ...payload,
    extraFields: payload.extraFields || {},
    processes: payload.processes.map(({processCode, processName, requiresExcel, templateProfile, templateIds, dueDate, priority, assignedOperatorUserIds, processNote, items}) => ({
      processCode,
      processName,
      requiresExcel,
      templateProfile,
      templateIds: Array.isArray(templateIds) ? templateIds : [],
      dueDate: dueDate || "",
      priority: priority || payload.priority || "Medium",
      assignedOperatorUserIds: Array.isArray(assignedOperatorUserIds) ? assignedOperatorUserIds : (payload.assignedOperatorUserIds || []),
      processNote: processNote || "",
      items,
    })),
  };
  delete requestPayload.customFieldDefs;
  try {
    const result = await fetchJson("/api/request-groups", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify(requestPayload),
    });
    document.getElementById("combinedRequestMessage").innerHTML = "";
    if (submitButton) submitButton.textContent = "Request Submitted";
    showRequestCreatedDialog(result.groupId);
  } catch (error) {
    document.getElementById("combinedRequestMessage").innerHTML =
      `<div class="system-message">${E(error.message)}</div>`;
    if (submitButton) {
      submitButton.disabled = false;
      submitButton.textContent = "Create Request";
    }
    if (previousButton) previousButton.disabled = false;
  }
}

async function listRequestGroups(
  status = "",
  button = null,
  dismissBadge = false,
  selectedGroupId = null,
  preserveFilters = false
) {
  if (typeof resetPreviewState === "function") resetPreviewState();
  navigationState.source = "request-list";
  navigationState.listStatus = status || "";
  requestHistorySelectedId = selectedGroupId;
  if (selectedGroupId && !preserveFilters) requestHistoryFilters[status || ""] = {};
  navOn(button, dismissBadge);
  const work = document.getElementById("work");
  const listRequest = ++workspaceListSequence;
  requestDetailSequence++;
  const previousTable = preserveFilters ? work.querySelector(".request-history-table-wrap") : null;
  const scroll = previousTable ? {top: previousTable.scrollTop, left: previousTable.scrollLeft} : null;
  closeRequestDrawer();
  work.innerHTML = '<div class="empty">Loading requests...</div>';
  const sharedHistory = role === "owner" && !status;
  try {
    const query = status
      ? `?status=${encodeURIComponent(status)}`
      : sharedHistory ? "?scope=history" : "";
    let groups = await fetchJson(
      `/api/request-groups${query}`,
      {cache: "no-store"}
    );
    if (listRequest !== workspaceListSequence) return;
    const savedFilters = requestHistoryFilters[status || ""] || {};
    const productOptions = [...new Map(
      groups
        .filter(group => group.product_code || group.product_name)
        .map(group => {
          const value = String(group.product_code || group.product_name).trim();
          const label = group.product_name && group.product_code && group.product_name !== group.product_code
            ? `${group.product_name} (${group.product_code})`
            : value;
          return [value.toLowerCase(), {value, label}];
        })
    ).values()].sort((a, b) => a.value.localeCompare(b.value));
    const operatorOptions = [...new Set(
      groups.flatMap(group =>
        String(group.assigned_operators || group.assigned_operator_name || "")
          .split(",")
          .map(name => name.trim())
          .filter(Boolean)
      )
    )].sort((a, b) => a.localeCompare(b));
    work.innerHTML = `
      <div class="request-history-layout" id="requestHistoryLayout">
        <section class="request-history-browser" aria-label="Request history">
          <div class="request-history-filters">
        <label>
          Search request
          <input id="requestHistorySearch" type="search"
            value="${E(savedFilters.search || "")}"
            placeholder="Search request" autocomplete="off">
        </label>
        <label>
          Product
          <input id="requestHistoryProduct" type="search"
            list="requestHistoryProductOptions"
            value="${E(savedFilters.product || "")}"
            placeholder="Product code or name" autocomplete="off">
          <datalist id="requestHistoryProductOptions">
            ${productOptions.map(option => `<option value="${E(option.value)}">${E(option.label)}</option>`).join("")}
          </datalist>
        </label>
        <details class="request-extra-filters"><summary>More filters</summary><div class="form-grid"><label>
          Due from
          <input id="requestHistoryDueFrom" type="date"
            value="${E(savedFilters.dueFrom || "")}">
        </label>
        <label>
          Due to
          <input id="requestHistoryDueTo" type="date"
            value="${E(savedFilters.dueTo || "")}">
        </label>
        ${role !== "operator" ? `<label>
          Assigned Operator
          <input id="requestHistoryOperator" type="search"
            list="requestHistoryOperatorOptions"
            value="${E(savedFilters.operator || "")}"
            placeholder="Operator name" autocomplete="off">
          <datalist id="requestHistoryOperatorOptions">
            ${operatorOptions.map(name => `<option value="${E(name)}"></option>`).join("")}
          </datalist>
        </label>` : ""}
        <label class="request-history-overdue-filter">
          <input id="requestHistoryOverdueOnly" type="checkbox"${savedFilters.overdueOnly ? " checked" : ""}>
          Overdue only
        </label></div></details>
        <label>Status<select id="requestHistoryStatus">
          <option value="">All statuses</option>
          ${["PENDING_REQUEST", "ASSIGNED", "PENDING_REVIEW", "REJECTED", "APPROVED", "CANCELLED"].map(value =>
            `<option value="${value}"${savedFilters.status === value ? " selected" : ""}>${E(workflowStatusLabel(value))}</option>`).join("")}
        </select></label>
        <label>Sort<select id="requestHistorySort">
          ${[["due", "Due date · earliest"], ["due-latest", "Due date · latest"], ["priority", "Priority · highest"], ["priority-lowest", "Priority · lowest"], ["name", "Request name"]].map(([value, label]) =>
            `<option value="${value}"${savedFilters.sort === value ? " selected" : ""}>${label}</option>`).join("")}
        </select></label>
          </div>
          <div class="request-history-list-heading">
            <p id="requestHistorySummary" aria-live="polite"></p>
            <div class="actions">
              <button type="button" onclick="listRequestGroups(${J(status)}, findRequestListButton(${J(status)}), false, requestHistorySelectedId, true)">Refresh</button>
              <button id="requestHistoryClear" type="button">Clear filters</button>
            </div>
          </div>
          <div id="requestHistoryResults"></div>
        </section>
        <dialog id="requestDrawer" class="request-drawer" aria-labelledby="requestDrawerTitle">
          <header class="request-drawer-heading"><h2 id="requestDrawerTitle">Request details</h2><button type="button" onclick="closeRequestDrawer()">Back to queue</button></header>
          <div id="requestHistoryDetail" class="request-history-detail" aria-live="polite"><div class="empty">Select a request to view its details.</div></div>
        </dialog>
      </div>
    `;
    const results = document.getElementById("requestHistoryResults");
    const summary = document.getElementById("requestHistorySummary");
    const clearButton = document.getElementById("requestHistoryClear");
    const filterInputs = [
      "requestHistorySearch",
      "requestHistoryProduct",
      "requestHistoryDueFrom",
      "requestHistoryDueTo",
      "requestHistoryOperator",
    ].map(id => document.getElementById(id));
    const overdueOnlyInput = document.getElementById("requestHistoryOverdueOnly");
    const statusInput = document.getElementById("requestHistoryStatus");
    const sortInput = document.getElementById("requestHistorySort");
    let quickFilter = savedFilters.quick || "";
    const actorUserId = typeof currentUser !== "undefined" ? (currentUser?.userId ?? null) : null;
    const renderGroups = () => {
      const previousScroll = work.querySelector(".request-history-table-wrap");
      const position = previousScroll ? {top: previousScroll.scrollTop, left: previousScroll.scrollLeft} : null;
      const [
        searchInput,
        productInput,
        dueFromInput,
        dueToInput,
        operatorInput,
      ] = filterInputs;
      const normalizedSearch = searchInput.value.trim().toLowerCase();
      const normalizedProduct = productInput.value.trim().toLowerCase();
      const operator = operatorInput?.value || "";
      const dueFrom = dueFromInput.value;
      const dueTo = dueToInput.value;
      const overdueOnly = Boolean(overdueOnlyInput?.checked);
      const filteredGroups = filterWorkspaceRequests(groups, {
        search: normalizedSearch, product: normalizedProduct, operator, role, userId: actorUserId,
        dueFrom, dueTo, overdueOnly, status: statusInput.value, sort: sortInput.value, quick: quickFilter,
      });
      requestHistoryFilters[status || ""] = Object.fromEntries([
        ["search", searchInput.value],
        ["product", productInput.value],
        ["dueFrom", dueFrom],
        ["dueTo", dueTo],
        ["operator", operator],
        ["overdueOnly", overdueOnly],
        ["status", statusInput.value], ["sort", sortInput.value], ["quick", quickFilter],
      ]);
      summary.textContent = `Showing ${filteredGroups.length} of ${groups.length} requests`;
      results.innerHTML = workspaceRequestTable(filteredGroups, requestHistorySelectedId, role, sharedHistory, actorUserId);
      const table = work.querySelector(".request-history-table-wrap");
      if (table && position) { table.scrollTop = position.top; table.scrollLeft = position.left; }
    };
    workspaceReplaceRequest = group => {
      if (listRequest !== workspaceListSequence || !work.isConnected) return;
      const processes = group.processes || [];
      const updated = {
        ...group,
        pending_review_process_count: processes.filter(process => process.status === "PENDING_REVIEW").length,
      };
      groups = groups.map(item => String(item.group_id) === String(group.group_id) ? {...item, ...updated} : item);
      if (status) {
        groups = groups.filter(item => {
          if (
            role === "operator"
            && actorUserId != null
            && ["PENDING_REVIEW", "PENDING_REQUEST", "REJECTED"].includes(status)
          ) {
            const myProcesses = (item.processes || []).filter(process =>
              Array.isArray(process.assigned_operator_user_ids)
              && process.assigned_operator_user_ids.some(uid => uid != null && String(uid) === String(actorUserId))
            );
            if (!myProcesses.length) return false;
            if (status === "PENDING_REQUEST") {
              return myProcesses.some(process => process.status === "PENDING_REQUEST")
                && !["APPROVED", "CANCELLED"].includes(item.status);
            }
            if (status === "PENDING_REVIEW") {
              return myProcesses.some(process => process.status === "PENDING_REVIEW")
                && !myProcesses.some(process => ["PENDING_REQUEST", "REJECTED"].includes(process.status));
            }
            if (status === "REJECTED") {
              return myProcesses.some(process => process.status === "REJECTED")
                && !["APPROVED", "CANCELLED"].includes(item.status);
            }
          }
          if (item.status === status) return true;
          if (["PENDING_REVIEW", "PENDING_REQUEST", "REJECTED"].includes(status)) {
            return (item.processes || []).some(process => process.status === status)
              && (status === "PENDING_REVIEW" || !["APPROVED", "CANCELLED"].includes(item.status));
          }
          return false;
        });
      }
      renderGroups();
      if (scroll) {
        const table = work.querySelector(".request-history-table-wrap");
        if (table) { table.scrollTop = scroll.top; table.scrollLeft = scroll.left; }
      }
    };
    initializeRequestDrawer(document.getElementById("requestDrawer"));
    const visibleFilterInputs = filterInputs.filter(Boolean);
    visibleFilterInputs.forEach(input => input.addEventListener("input", renderGroups));
    statusInput.addEventListener("change", renderGroups);
    sortInput.addEventListener("change", renderGroups);
    overdueOnlyInput?.addEventListener("change", renderGroups);
    clearButton.addEventListener("click", () => {
      visibleFilterInputs.forEach(input => { input.value = ""; });
      if (overdueOnlyInput) overdueOnlyInput.checked = false;
      statusInput.value = "";
      sortInput.value = "due";
      quickFilter = "";
      renderGroups();
      filterInputs[0].focus();
    });
    renderGroups();
    const initialGroupId = selectedGroupId;
    if (initialGroupId) {
      await openRequestGroup(initialGroupId, "requestHistoryDetail");
    }
  } catch (error) {
    if (listRequest !== workspaceListSequence) return;
    work.innerHTML = `<div class="system-message">${E(error.message)}</div>`;
  }
}

async function openRequestGroup(groupId, targetId = null) {
  if (typeof resetPreviewState === "function") resetPreviewState();
  const splitLayout = document.getElementById("requestHistoryLayout");
  const detail = document.getElementById("requestHistoryDetail");
  const workflow = document.getElementById("workflow");
  const splitView = Boolean(
    splitLayout
    && detail
    && (
      targetId === "requestHistoryDetail"
      || (!targetId && workflow && !workflow.classList.contains("hide"))
    )
  );
  const work = splitView ? detail : document.getElementById("work");
  if (!work) return;
  const detailRequest = ++requestDetailSequence;
  if (splitView) showRequestDrawer();
  work.innerHTML = '<div class="empty">Loading request details...</div>';
  try {
    const group = await fetchJson(`/api/request-groups/${encodeURIComponent(groupId)}`, {cache: "no-store"});
    if (detailRequest !== requestDetailSequence || !work.isConnected) return;
    if (splitView) workspaceReplaceRequest?.(group);
    const canEditRequest = role === "owner" && group.can_edit_request === true;
    const readOnly = role === "owner" && !canEditRequest;
    group.processes = group.processes.map(process => ({
      ...process,
      requires_excel: process.requires_excel !== false
        && process.requires_excel !== 0,
    }));
    const isCombinedRequest = !group.is_single_request;
    const openProcesses = group.processes.filter(process =>
      ["PENDING_REQUEST", "REJECTED"].includes(process.status)
    );
    const canContributeRequestFiles = role === "operator" && isCombinedRequest
      && Array.isArray(group.assigned_operator_user_ids)
      && group.assigned_operator_user_ids.map(Number).includes(Number(currentUser?.userId));
    currentCombinedGroupId = isCombinedRequest ? group.group_id : null;
    currentCombinedSubmissionIds = {};
    currentCombinedActiveSubmissionIds = {};
    currentCombinedRequestIds = openProcesses.filter(process => process.requires_excel)
      .map(process => process.request_id);
    currentCombinedHasSubmittedWorkbook = group.processes.some(process =>
      process.status === "PENDING_REVIEW"
      && process.submission_id && process.submission_status === "SUBMITTED"
    );
    group.processes.forEach(process => {
      const uploadedSubs = Array.isArray(process.submissions)
        ? process.submissions.filter(sub => String(sub?.status || "") === "UPLOADED")
        : [];
      const uploadedIds = uploadedSubs
        .map(sub => sub.submission_id || sub.submissionId)
        .filter(Boolean);
      if (!uploadedIds.length && process.submission_id && process.submission_status === "UPLOADED") {
        uploadedIds.push(process.submission_id);
      }
      if (uploadedIds.length) {
        currentCombinedActiveSubmissionIds[process.request_id] = uploadedIds;
      }
      if (process.requires_excel && process.submission_id
        && (process.submission_status === "UPLOADED"
          || (process.submission_status === "SUBMITTED" && !openProcesses.includes(process)))) {
        currentCombinedSubmissionIds[process.request_id] =
          process.submission_id;
      }
    });
    if (splitView) {
      requestHistorySelectedId = group.group_id;
      document.querySelectorAll(".request-history-row").forEach(button => {
        button.setAttribute(
          "aria-pressed",
          String(button.dataset.groupId === String(group.group_id))
        );
      });
    }
    const productDisplay = group.product_name && group.product_code && group.product_name !== group.product_code
      ? `${group.product_name} (${group.product_code})`
      : (group.product_name || group.product_code || "-");
    work.innerHTML = `
      ${splitView ? "" : `<button type="button" onclick="listRequestGroups(${J(navigationState.listStatus)})">Back</button>`}
      <h3>${E(group.group_id)} — ${E(group.group_name)}</h3>
      <div class="request-status-banner">
        <div class="workflow-next-step" data-workflow-status="${E(group.waiting_for_process_submissions ? "WAITING_FOR_PROCESSES" : group.status)}">
          <b>Request status:</b> ${E(group.waiting_for_process_submissions
            ? "Waiting for remaining processes"
            : workflowStatusLabel(group.status, isCombinedRequest ? true : group.processes[0]?.requires_excel))}
        </div>
        ${renderRequestWorkflowStepper(group.status, Boolean(group.waiting_for_process_submissions))}
      </div>
      ${groupRejectionNotice(group)}
      <div class="request-meta">
        ${role === "admin" || role === "owner" ? `<div>Owner: <b>${E(group.created_by || "-")}</b></div>` : ""}
        ${readOnly ? "<div>Access: <b>Read only</b></div>" : ""}
        <div>Product: <b>${E(productDisplay)}</b></div>
        <div>Operators: <b>${E(group.assigned_operators || group.assigned_operator_name || "-")}</b></div>
        <div>Build: <b>${E(group.build || "-")}</b></div>
        <div>Lot ID: <b>${E(group.lot_id || "-")}</b></div>
        <div>Quantity: <b>${E(group.quantity || "-")}</b></div>
        <div>Created at: <b>${group.created_at ? E(formatSubmissionTimestamp(group.created_at)) : "-"}</b></div>
        ${group.laserscribe ? `<div>Laserscribe: <b>${E(group.laserscribe)}</b></div>` : ""}
        ${Object.entries(group.extra_fields || {})
          .filter(([code, val]) => code !== "laserscribe" && String(val || "").trim())
          .map(([code, val]) => {
            const fieldLabel = group.extra_field_labels?.[code] || code.replace(/_/g, " ");
            return `<div>${E(fieldLabel)}: <b>${E(val)}</b></div>`;
          }).join("")}
      </div>
      ${requestNoteSection(
        group.note,
        group.timeline,
        canEditRequest ? requestNoteForm(group.group_id, true, splitView ? "requestHistoryDetail" : null) : ""
      )}
      ${!isCombinedRequest || role === "owner" ? "" : `
        <div class="combined-progress">
          Workbooks uploaded: <span id="combinedUploadProgressCount">${group.processes.filter(process =>
            process.requires_excel
            && process.submission_id
            && (
              process.submission_status === "UPLOADED"
              || (
                process.submission_status === "SUBMITTED"
                && !["PENDING_REQUEST", "REJECTED"].includes(process.status)
              )
            )
          ).length}</span>/${group.processes.filter(process => process.requires_excel).length}
          ${role === "operator" ? `
            <button type="button" class="combined-refresh-button"
              onclick="openRequestGroup(${J(group.group_id)}${splitView ? `, ${J(targetId)}` : ""})">
              Refresh
            </button>
          ` : ""}
        </div>
      `}
      ${
        role === "admin"
          ? adminGroupStatusEditor(group)
          : ""
      }
      ${group.processes.map(process => {
        const procOverdueDays = requestOverdueDays(process.due_date, process.status);
        const canOperatorActOnProcess = isAssignedOperatorForProcess(process);
        const canOperatorAccessFiles = canOperatorActOnProcess || canContributeRequestFiles;
        const canEditPostSubmitFiles = (
          process.requires_excel
          && process.status === "PENDING_REVIEW"
          && (canOperatorActOnProcess || role === "admin")
        );
        const canImport = (
          canOperatorAccessFiles
          && process.requires_excel
          && openProcesses.includes(process)
        ) || canEditPostSubmitFiles;
        const processUploadedIds = currentCombinedActiveSubmissionIds[process.request_id] || [];
        const canSubmitProcess = isCombinedRequest && canContributeRequestFiles && openProcesses.includes(process);
        const canCommentSubmitted = role === "owner" && canEditRequest;
        const submissionActions = (
            process.requires_excel
            || (Array.isArray(process.submissions) && process.submissions.length > 0)
          )
          && (canOperatorAccessFiles || role === "admin"
            || (role === "owner" && process.submission_status === "SUBMITTED"))
          ? `<div id="${submissionActionsId(process.request_id)}" class="actions">
              ${Array.isArray(process.submissions) && process.submissions.length && typeof submissionFileListMarkup === "function"
                ? submissionFileListMarkup(
                    process.submissions,
                    process.request_id,
                    `uploadResult-group-${String(process.request_id).replaceAll(/[^a-zA-Z0-9_-]/g, "-")}`,
                    isCombinedRequest,
                    canImport,
                    {canReplace: canImport, canCommentSubmitted},
                  )
                : process.submission_id ? submissionActionButtons(process.submission_id) : ""}
            </div>`
          : "";
        return `
        <details class="panel request-process-panel" open>
          <summary class="request-process-summary">
            <span class="request-process-title">${E(process.process_order)}. ${E(process.process_name)} <span class="tag" data-workflow-status="${E(process.status)}">${E(workflowStatusLabel(process.status, process.requires_excel))}</span>${process.priority ? ` <span class="tag" data-priority="${E(process.priority)}">${E(process.priority)} priority</span>` : ""}${process.assigned_operators || process.assigned_operator_name ? ` <span class="tag">Assigned: ${E(process.assigned_operators || process.assigned_operator_name)}</span>` : ""}${process.due_date ? ` <span class="tag ${procOverdueDays > 0 ? "dashboard-overdue" : ""}">Due: ${E(process.due_date)}${procOverdueDays > 0 ? ` · Overdue ${procOverdueDays}d` : ""}</span>` : ""}${process.template_profile_label ? ` <span class="tag">${E(process.template_profile_label)}</span>` : ""}</span>
          </summary>
          <div class="request-process-body">
          ${renderProcessNotes(group.group_id, process, canEditRequest && !["APPROVED", "CANCELLED"].includes(process.status))}
          ${
            canEditRequest
            && !["APPROVED", "CANCELLED"].includes(process.status)
              ? `<div class="process-settings-bar">
                  ${renderProcessDueDateEditor(group.group_id, process)}${renderProcessPriorityEditor(group.group_id, process)}${renderProcessOperatorsEditor(group.group_id, process)}
                  ${
                    isCombinedRequest
                      ? `<div class="owner-excel-toggle actions">
                          <label class="process-excel-toggle-label">
                            <input type="checkbox" id="ownerExcelReq-${E(process.request_id)}"${process.requires_excel ? " checked" : ""}>
                            File required
                          </label>
                          <button type="button" onclick="updateProcessExcelRequired(${J(group.group_id)}, ${J(process.request_id)}, ${J(targetId)})">
                            Update
                          </button>
                        </div>`
                      : ""
                  }
                </div>`
              : ""
          }
          ${dataTable(process.items)}
          ${
            canEditRequest
            && !["APPROVED", "CANCELLED"].includes(process.status)
            && Array.isArray(process.items)
            && process.items.length
              ? renderProcessSpecEditor(group.group_id, process)
              : ""
          }
          ${(() => {
            const templateEditorParts = (
              canEditRequest
              && process.requires_excel
              && group.product_code
              && process.process_code
              && !["APPROVED", "CANCELLED"].includes(process.status)
            )
              ? renderProcessTemplateEditorParts(group, process)
              : {buttonHtml: "", panelHtml: ""};
            return `
          <div class="process-files-zone">
            ${!process.requires_excel ? '<div class="submission-trace">Excel file not required for this process.</div>' : ""}
            ${
              process.requires_excel
              && group.product_code
              && process.process_code
              && (role !== "operator" || canOperatorAccessFiles)
              && typeof processTemplateDownloadArea === "function"
                ? processTemplateDownloadArea(
                    process.request_id,
                    group.product_code,
                    process.process_code,
                    process.template_profile || "",
                    process.selected_templates || null,
                    process.submissions || null,
                    templateEditorParts.buttonHtml,
                    templateEditorParts.panelHtml
                  )
                : ""
            }`;
          })()}
            ${
              canImport
                ? uploadArea(
                    process.request_id,
                    `group-${process.request_id}`,
                    isCombinedRequest,
                    Boolean(process.submission_id),
                    process.submission_status === "UPLOADED"
                      ? process.submission_id
                      : "",
                    submissionActions
                  )
                : submissionActions
            }
            <div id="prevComments-${E(process.request_id)}">${typeof previousFileCommentsMarkup === "function" ? previousFileCommentsMarkup(process.previous_file_comments) : ""}</div>
          </div>
          ${process.operator_note?.trim()
            ? `<div class="process-operator-note-box request-note-content"><b>Operator Note:</b> ${E(process.operator_note.trim())}</div>`
            : ""}
          ${renderProcessOperatorNotes(group.group_id, process, group.can_edit_operator_note)}
          ${
            canSubmitProcess
              ? `<div class="actions process-submit-actions">
                  <button id="${processSubmitButtonId(process.request_id)}" class="primary" type="button"
                    data-requires-excel="${process.requires_excel ? "1" : "0"}"
                    ${process.requires_excel && !processUploadedIds.length ? "disabled" : ""}
                    onclick="submitCombinedProcess(${J(group.group_id)}, ${J(process.request_id)}, ${J(process.process_name)}, ${process.requires_excel ? "true" : "false"}${splitView ? `, ${J(targetId)}` : ""})">
                    Submit Process
                  </button>
                </div>`
              : ""
          }
          </div>
        </details>
      `;
      }).join("")}
      ${group.operator_note?.trim() && !group.processes.some(p => p.operator_note?.trim())
        ? `<section class="panel request-note-panel operator-note-panel"><h3>Operator Note</h3><div class="request-note-content">${E(group.operator_note.trim())}</div></section>`
        : ""}
      ${canEditRequest ? ownerRequestCancelForm(group) : ""}
      ${canEditRequest ? ownerRequestReviewActions(group) : ""}
      ${groupTimelineSection(group.timeline)}
    `;
    checkProcessTemplateAvailability();
    updateCombinedSubmitButton();
    if (canEditRequest) {
      void loadProcessOperatorsEditors(group);
      if (isCombinedRequest && document.getElementById("groupOperatorEditor")) {
        void loadGroupOperatorEditor(group);
      }
    }
  } catch (error) {
    if (detailRequest !== requestDetailSequence) return;
    work.innerHTML = `<div class="system-message">${E(error.message)}</div>`;
  }
}

function groupRejectionNotice(group) {
  const processes = group.processes || [];
  const rejectedProcess = processes.find(
    process => process.status === "REJECTED" && String(process.review_note || "").trim()
  );
  const isRejected = group.status === "REJECTED"
    || processes.some(process => process.status === "REJECTED");
  const note = String(group.review_note || rejectedProcess?.review_note || "").trim();
  if (!isRejected || !note) return "";
  const reviewer = group.reviewed_by || rejectedProcess?.reviewed_by || "";
  const reviewedAt = group.reviewed_at || rejectedProcess?.reviewed_at || "";
  const formattedTime = reviewedAt
    ? (typeof formatSubmissionTimestamp === "function"
      ? formatSubmissionTimestamp(reviewedAt)
      : String(reviewedAt))
    : "";
  return `
    <section class="panel reject-note rejection-notice-panel">
      <h3>Rejection Reason</h3>
      <div class="request-note-content">${E(note)}</div>
      ${reviewer ? `<small class="muted">Reviewed by ${E(reviewer)}${formattedTime ? ` · ${E(formattedTime)}` : ""}</small>` : ""}
    </section>
  `;
}

function groupTimelineSection(events) {
  if (!Array.isArray(events) || !events.length) return "";
  const formatDate = value => (
    typeof formatActivityDate === "function"
      ? formatActivityDate(value)
      : typeof formatSubmissionTimestamp === "function"
        ? formatSubmissionTimestamp(value)
        : String(value || "-")
  );
  return `
    <section class="panel request-timeline-panel">
      <h3>Request Timeline</h3>
      <ol class="request-timeline-list">
        ${events.map(event => {
          const statusChanged = event.old_status !== event.new_status;
          const notePrefix = "Owner note: ";
          const isOwnerNote = String(event.note || "").startsWith(notePrefix);
          const title = isOwnerNote
            ? "Owner note"
            : statusChanged
              ? `${event.old_status || "Created"} → ${event.new_status}`
              : "Request updated";
          const note = isOwnerNote
            ? String(event.note).slice(notePrefix.length)
            : event.note;
          return `
            <li>
              <b>${E(title.replaceAll("_", " "))}</b>
              <small class="muted">${E(event.changed_by || "System")} · ${E(formatDate(event.changed_at))}</small>
              ${note ? `<div class="request-timeline-note">${E(note)}</div>` : ""}
            </li>
          `;
        }).join("")}
      </ol>
    </section>
  `;
}

function requestOverdueDays(dueDate, status = "") {
  if (["APPROVED", "CANCELLED"].includes(String(status || "").toUpperCase())) {
    return 0;
  }
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(dueDate || "").trim());
  if (!match) return 0;
  const due = Date.UTC(Number(match[1]), Number(match[2]) - 1, Number(match[3]));
  const now = new Date();
  const today = Date.UTC(now.getFullYear(), now.getMonth(), now.getDate());
  return due < today ? Math.floor((today - due) / 86400000) : 0;
}

function renderProcessSpecEditor(groupId, process) {
  const safeId = String(process.request_id || "").replaceAll(/[^A-Za-z0-9_-]/g, "_");
  const panelId = `specEditor-${safeId}`;
  const noteId = `specEditorNote-${safeId}`;
  return `
    <div class="actions" style="margin-top:8px">
      <button type="button" onclick="toggleProcessSpecEditor(${J(panelId)})">Edit Specs</button>
    </div>
    <div id="${E(panelId)}" class="spec-editor-panel hide">
      <h4>Edit Specifications — ${E(process.process_name)}</h4>
      <div class="wrap">
        <table>
          <thead>
            <tr><th>Data</th><th>Sample Size</th><th>LSL</th><th>Target</th><th>USL</th><th>Expected</th><th>Unit</th></tr>
          </thead>
          <tbody>
            ${(process.items || []).map(item => `
              <tr class="spec-editor-row" data-data-code="${E(item.DataCode || "")}">
                <td><b>${E(item.DataName || item.DataCode)}</b><br><small class="muted">${E(item.DataCode)}</small></td>
                <td><input type="text" data-spec-field="SampleSize" maxlength="200" value="${E(item.SampleSize ?? "")}"></td>
                <td><input type="text" data-spec-field="LSL" maxlength="200" value="${E(item.LSL ?? "")}"></td>
                <td><input type="text" data-spec-field="Target" maxlength="200" value="${E(item.Target ?? "")}"></td>
                <td><input type="text" data-spec-field="USL" maxlength="200" value="${E(item.USL ?? "")}"></td>
                <td><input type="text" data-spec-field="ExpectedValue" maxlength="200" value="${E(item.ExpectedValue ?? "")}"></td>
                <td><input type="text" data-spec-field="StandardUnit" maxlength="200" value="${E(item.StandardUnit ?? "")}"></td>
              </tr>
            `).join("")}
          </tbody>
        </table>
      </div>
      <label class="request-note-label" for="${E(noteId)}">
        Specification Change Reason (optional)
        <input id="${E(noteId)}" type="text" maxlength="500" placeholder="Optional reason for updating specs">
      </label>
      <div class="actions">
        <button type="button" onclick="toggleProcessSpecEditor(${J(panelId)}, false)">Cancel</button>
        <button type="button" class="primary" onclick="saveProcessSpecs(${J(groupId)}, ${J(process.request_id)}, ${J(panelId)}, ${J(noteId)})">Save Specs</button>
      </div>
    </div>
  `;
}

function toggleProcessSpecEditor(panelId, forceOpen = null) {
  const panel = document.getElementById(panelId);
  if (!panel) return;
  if (forceOpen === null) panel.classList.toggle("hide");
  else panel.classList.toggle("hide", !forceOpen);
}

function processOperatorNoteEntries(groupId, requestId, notes, canEdit = false) {
  const currentId = typeof currentUser !== "undefined" ? currentUser?.userId : null;
  return (Array.isArray(notes) ? notes : []).map(note => {
    const canEditEntry = canEdit && currentId != null && String(note.authorUserId) === String(currentId);
    const ts = typeof formatSubmissionTimestamp === "function"
      ? formatSubmissionTimestamp(note.updatedAt)
      : String(note.updatedAt || "");
    return `
    <div class="process-operator-note-box">
      <div class="process-operator-note-meta">
        <b>${E(note.author)}</b>
        <time class="muted" datetime="${E(note.updatedAt)}">${E(ts)}</time>
      </div>
      <div class="request-note-content">${E(note.text)}</div>
      ${canEditEntry ? `
        <details class="process-operator-note-editor">
          <summary>Edit Note</summary>
          <form class="request-note-form" data-mode="edit" data-group-id="${E(groupId)}" data-request-id="${E(requestId)}"
            data-note-id="${E(note.noteId || "")}" data-updated-at="${E(note.updatedAt || "")}"
            onsubmit="event.preventDefault(); saveProcessOperatorNote(this)">
            <textarea name="note" aria-label="Edit Operator note" maxlength="1000" rows="2"
              placeholder="Edit note" required>${E(note.text || "")}</textarea>
            <button type="submit" class="primary">Save Note</button>
          </form>
        </details>
      ` : ""}
    </div>`;
  }).join("");
}

function renderProcessOperatorNotes(groupId, process, canEdit) {
  const notes = process.operator_notes || [];
  canEdit = role === "operator" && canEdit;
  if (!notes.length && !canEdit) return "";
  return `
    <section class="process-operator-notes" aria-label="Operator notes for ${E(process.process_name)}">
      <h4>Operator Notes</h4>
      <div class="process-operator-note-list">${processOperatorNoteEntries(groupId, process.request_id, notes, canEdit)}</div>
      ${canEdit ? `
        <details class="process-operator-note-editor process-operator-note-add">
          <summary>Add Note</summary>
          <form class="request-note-form" data-mode="add" data-group-id="${E(groupId)}" data-request-id="${E(process.request_id)}"
            onsubmit="event.preventDefault(); saveProcessOperatorNote(this)">
            <textarea id="operatorProcessNote-${E(process.request_id)}" name="note"
              aria-label="Operator note for ${E(process.process_name)}" maxlength="1000" rows="2"
              placeholder="Write a new note" required></textarea>
            <button type="submit" class="primary">Add Note</button>
          </form>
        </details>
        <div class="process-operator-note-message muted" role="status"></div>
      ` : ""}
    </section>
  `;
}

async function saveProcessOperatorNote(form) {
  const editor = form.closest("details");
  const section = form.closest(".process-operator-notes");
  const message = section?.querySelector('[role="status"]');
  const button = form.querySelector('button[type="submit"]');
  const input = form.elements.note;
  const note = input.value.trim();
  if (button.disabled) return;
  if (!note) {
    if (message) message.textContent = "Enter a note before saving.";
    input.focus();
    return;
  }
  const mode = form.dataset.mode === "add" ? "add" : "edit";
  const {groupId, requestId, noteId, updatedAt} = form.dataset;
  button.disabled = true;
  input.readOnly = true;
  if (message) message.textContent = "";
  try {
    const result = await fetchJson(
      `/api/request-groups/${encodeURIComponent(groupId)}/processes/${encodeURIComponent(requestId)}/operator-note`,
      mode === "add"
        ? {
            method: "POST",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify({note}),
          }
        : {
            method: "PUT",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify({
              note,
              noteId: noteId || null,
              expectedUpdatedAt: updatedAt || null,
            }),
          },
    );
    const listEl = section?.querySelector(".process-operator-note-list");
    if (listEl) {
      listEl.innerHTML = processOperatorNoteEntries(groupId, requestId, result.operatorNotes, true);
    }
    if (mode === "add") {
      input.value = "";
    }
    if (editor) editor.open = false;
    const summary = editor?.querySelector("summary");
    if (summary) {
      summary.textContent = mode === "add" ? "Add Note" : "Edit Note";
      summary.focus();
    }
    if (message) message.textContent = mode === "add" ? "Note added." : "Note saved.";
  } catch (error) {
    if (message) message.textContent = error.message;
  } finally {
    input.readOnly = false;
    button.disabled = false;
  }
}

function renderRequestWorkflowStepper(status, waitingForProcesses = false) {
  const code = String(status || "").trim().toUpperCase();
  const isCancelled = code === "CANCELLED";
  const isRejected = code === "REJECTED";
  const isReview = code === "PENDING_REVIEW" && !waitingForProcesses;
  const isApproved = code === "APPROVED";
  const steps = [
    {label: "Created", state: "done"},
    {
      label: isRejected ? "Returned for Changes" : "Operator Upload",
      state: isCancelled ? "cancelled" : (isReview || isApproved ? "done" : (isRejected ? "rejected" : "active")),
    },
    {
      label: "Owner Review",
      state: isCancelled ? "cancelled" : (isApproved ? "done" : (isReview ? "active" : "pending")),
    },
    {
      label: isCancelled ? "Cancelled" : "Approved",
      state: isCancelled ? "cancelled" : (isApproved ? "done" : "pending"),
    },
  ];
  return `
    <ol class="workflow-stepper" aria-label="Request workflow progress">
      ${steps.map((step, index) => `
        <li class="workflow-step" data-step-state="${E(step.state)}">
          <span class="workflow-step-index" aria-hidden="true">${step.state === "done" ? "✓" : index + 1}</span>
          <span class="workflow-step-label">${E(step.label)}</span>
        </li>
      `).join("")}
    </ol>
  `;
}

function normalizeProcessNoteList(process) {
  const list = Array.isArray(process?.process_notes)
    ? process.process_notes.filter(item => item && String(item.text || "").trim())
    : [];
  if (list.length) return list;
  const legacyText = String(process?.process_note || "").trim();
  return legacyText
    ? [{noteId: "legacy-process-note", author: "", text: legacyText, createdAt: "", updatedAt: ""}]
    : [];
}

function renderProcessNotes(groupId, process, canEdit = false) {
  const notes = normalizeProcessNoteList(process);
  if (!notes.length && !canEdit) return "";
  const safeReqId = String(process.request_id || "").replaceAll(/[^A-Za-z0-9_-]/g, "_");
  const formatTs = value => {
    if (!value) return "";
    return typeof formatSubmissionTimestamp === "function"
      ? formatSubmissionTimestamp(value)
      : String(value);
  };
  const notesHtml = notes.map((note, idx) => {
    const noteId = note.noteId || `legacy-pnote-${idx}`;
    const safeNoteKey = String(noteId).replaceAll(/[^A-Za-z0-9_-]/g, "_");
    const editInputId = `processNoteEdit-${safeReqId}-${safeNoteKey}`;
    const createdText = formatTs(note.createdAt || note.updatedAt);
    const editedLater = Boolean(note.updatedAt && note.createdAt && note.updatedAt !== note.createdAt);
    const editedText = editedLater ? formatTs(note.updatedAt) : "";
    const metaParts = [
      note.author ? E(note.author) : "",
      createdText ? `<time datetime="${E(note.createdAt || note.updatedAt || "")}">${E(createdText)}</time>` : "",
      editedText ? `Edited <time datetime="${E(note.updatedAt)}">${E(editedText)}</time>` : "",
    ].filter(Boolean);
    return `
      <div class="process-note-box" data-note-id="${E(noteId)}">
        <div class="process-note-header">
          <b>Process Note${notes.length > 1 ? ` #${idx + 1}` : ""}</b>
          ${metaParts.length ? `<span class="process-note-meta muted">${metaParts.join(" · ")}</span>` : ""}
        </div>
        <div class="request-note-content">${E(note.text)}</div>
        ${canEdit ? `
          <details class="process-note-inline-editor">
            <summary>Edit</summary>
            <div class="process-note-inline-form">
              <label class="request-note-label" for="${E(editInputId)}">
                Edit Process Note — ${E(process.process_name)}
                <textarea id="${E(editInputId)}" maxlength="1000" rows="2"
                  placeholder="Update note or leave blank to remove">${E(note.text || "")}</textarea>
              </label>
              <div class="actions">
                <button type="button" class="primary"
                  onclick="saveProcessNote(${J(groupId)}, ${J(process.request_id)}, ${J(editInputId)}, {mode: 'edit', noteId: ${J(noteId)}})">
                  Save Note
                </button>
              </div>
            </div>
          </details>
        ` : ""}
      </div>
    `;
  }).join("");
  const addInputId = `processNoteAdd-${safeReqId}`;
  return `
    <div class="process-notes-section">
      ${notesHtml}
      ${canEdit ? `
        <details class="process-note-inline-editor process-note-add-editor">
          <summary>Add Process Note</summary>
          <div class="process-note-inline-form">
            <label class="request-note-label" for="${E(addInputId)}">
              Add Process Note — ${E(process.process_name)}
              <textarea id="${E(addInputId)}" maxlength="1000" rows="2"
                placeholder="Write a new note for this process"></textarea>
            </label>
            <div class="actions">
              <button type="button" class="primary"
                onclick="saveProcessNote(${J(groupId)}, ${J(process.request_id)}, ${J(addInputId)}, {mode: 'add'})">
                Add Note
              </button>
            </div>
          </div>
        </details>
      ` : ""}
    </div>
  `;
}

async function saveProcessNote(groupId, requestId, inputId, options = {}) {
  if (role !== "owner") return;
  const input = document.getElementById(inputId);
  const note = input?.value?.trim() || "";
  const mode = options?.mode === "add" ? "add" : "edit";
  const noteId = options?.noteId || "";
  if (mode === "add" && !note) {
    alert("Enter a process note before adding.");
    input?.focus();
    return;
  }
  try {
    await fetchJson(
      `/api/request-groups/${encodeURIComponent(groupId)}/processes/${encodeURIComponent(requestId)}/note`,
      {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify(noteId ? {note, mode, noteId} : {note, mode}),
      }
    );
    alert(mode === "add" ? "Process note added." : "Process note updated.");
    await refreshRequestAfterManage(groupId);
  } catch (error) {
    alert(error.message);
  }
}

function renderProcessPriorityEditor(groupId, process) {
  const safeId = String(process.request_id || "").replaceAll(/[^A-Za-z0-9_-]/g, "_");
  const selectId = `processPrioritySelect-${safeId}`;
  const noteId = `processPriorityNote-${safeId}`;
  const currentPrio = String(process.priority || "Medium");
  return `
    <details class="process-due-editor-panel">
      <summary>Process Priority: <b>${E(currentPrio)}</b> · Edit</summary>
      <div class="form-grid" style="margin-top:8px">
        <label>Priority
          <select id="${E(selectId)}">
            ${["High", "Medium", "Low"].map(level => `
              <option value="${level}"${currentPrio === level ? " selected" : ""}>${level}</option>
            `).join("")}
          </select>
        </label>
        <label>Reason (optional)
          <input id="${E(noteId)}" type="text" maxlength="500"
            placeholder="Optional reason for priority change">
        </label>
      </div>
      <div class="actions">
        <button type="button" class="primary"
          onclick="updateProcessPriority(${J(groupId)}, ${J(process.request_id)}, ${J(selectId)}, ${J(noteId)})">
          Save Priority
        </button>
      </div>
    </details>
  `;
}

async function updateProcessPriority(groupId, requestId, selectId, noteId) {
  if (role !== "owner") return;
  const priority = document.getElementById(selectId)?.value?.trim() || "";
  const note = document.getElementById(noteId)?.value?.trim() || "";
  if (!["High", "Medium", "Low"].includes(priority)) {
    alert("Select High, Medium, or Low priority.");
    return;
  }
  if (!confirmWorkflowAction(`Update Priority for this process in ${groupId} to ${priority}?`)) {
    return;
  }
  try {
    await fetchJson(
      `/api/request-groups/${encodeURIComponent(groupId)}/processes/${encodeURIComponent(requestId)}/priority`,
      {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({priority, note}),
      }
    );
    alert("Process priority updated.");
    await refreshRequestAfterManage(groupId);
  } catch (error) {
    alert(error.message);
  }
}

function renderProcessOperatorsEditor(groupId, process) {
  const safeId = String(process.request_id || "").replaceAll(/[^A-Za-z0-9_-]/g, "_");
  const listId = `processOperatorsList-${safeId}`;
  return `
    <details class="process-due-editor-panel">
      <summary>Assigned Operators: <b>${E(process.assigned_operators || process.assigned_operator_name || "-")}</b> · Edit</summary>
      <div id="${E(listId)}" class="operator-checkbox-list" style="margin-top:8px"
        data-request-id="${E(process.request_id)}"
        data-operator-ids="${E(JSON.stringify(process.assigned_operator_user_ids || []))}">
        Loading Operators...
      </div>
      <div class="actions" style="margin-top:8px">
        <button type="button" class="primary"
          onclick="updateProcessOperators(${J(groupId)}, ${J(process.request_id)}, ${J(listId)})">
          Save Operators
        </button>
      </div>
    </details>
  `;
}

function isAssignedOperatorForProcess(process) {
  if (role !== "operator") return false;
  if (!Array.isArray(process.assigned_operator_user_ids)) return true;
  const userId = Number(currentUser?.userId);
  return process.assigned_operator_user_ids.map(Number).includes(userId);
}

async function loadProcessOperatorsEditors(group) {
  const containers = [...(document.querySelectorAll?.("[id^='processOperatorsList-']") || [])];
  if (!containers.length) return;
  try {
    const raw = typeof loadActiveOperators === "function"
      ? await loadActiveOperators()
      : (await fetchJson("/api/operators", {cache: "no-store"}))?.operators;
    const activeOps = Array.isArray(raw) ? raw : [];
    containers.forEach(container => {
      let selectedIds = [];
      try {
        selectedIds = JSON.parse(container.dataset?.operatorIds || "[]").map(Number);
      } catch (_err) {
        selectedIds = [];
      }
      const selectedSet = new Set(selectedIds);
      container.innerHTML = activeOps.length
        ? activeOps.map(op => `
            <label>
              <input type="checkbox" class="process-operator-edit-check" value="${Number(op.user_id)}"${selectedSet.has(Number(op.user_id)) ? " checked" : ""}>
              <span>${E(op.display_name) || E(op.username)}</span>
            </label>
          `).join("")
        : '<span class="muted">No active Operators available.</span>';
    });
  } catch (error) {
    containers.forEach(container => {
      container.innerHTML = `<span class="system-message">${E(error.message)}</span>`;
    });
  }
}

async function updateProcessOperators(groupId, requestId, listId) {
  if (role !== "owner") return;
  const container = document.getElementById(listId);
  if (!container) return;
  const operatorIds = [...container.querySelectorAll(".process-operator-edit-check:checked")]
    .map(el => Number(el.value))
    .filter(Number.isInteger);
  if (!operatorIds.length) {
    alert("Select at least one active Operator.");
    return;
  }
  if (!confirmWorkflowAction(`Update assigned Operators for this process in ${groupId}?`)) {
    return;
  }
  try {
    await fetchJson(
      `/api/request-groups/${encodeURIComponent(groupId)}/processes/${encodeURIComponent(requestId)}/operators`,
      {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({assignedOperatorUserIds: operatorIds}),
      }
    );
    alert("Process Operators updated.");
    await refreshRequestAfterManage(groupId);
  } catch (error) {
    alert(error.message);
  }
}

function renderProcessDueDateEditor(groupId, process) {
  const safeId = String(process.request_id || "").replaceAll(/[^A-Za-z0-9_-]/g, "_");
  const dateInputId = `processDueDateInput-${safeId}`;
  const noteInputId = `processDueDateNote-${safeId}`;
  return `
    <details class="process-due-editor-panel">
      <summary>Process Due Date: <b>${E(process.due_date || "Not set")}</b> · Edit</summary>
      <div class="form-grid" style="margin-top:8px">
        <label>Due Date
          <input id="${E(dateInputId)}" type="date" value="${E(process.due_date || "")}">
        </label>
        <label>Reason (optional)
          <input id="${E(noteInputId)}" type="text" maxlength="500"
            placeholder="Optional reason for updating due date">
        </label>
      </div>
      <div class="actions">
        <button type="button" class="primary"
          onclick="updateProcessDueDate(${J(groupId)}, ${J(process.request_id)}, ${J(dateInputId)}, ${J(noteInputId)})">
          Save Due Date
        </button>
      </div>
    </details>
  `;
}

async function updateProcessDueDate(groupId, requestId, dateInputId, noteInputId) {
  if (role !== "owner") return;
  const dateInput = document.getElementById(dateInputId);
  const noteInput = document.getElementById(noteInputId);
  const dueDate = dateInput?.value?.trim() || "";
  const note = noteInput?.value?.trim() || "";
  if (dueDate && !/^\d{4}-\d{2}-\d{2}$/.test(dueDate)) {
    alert("Choose a valid Due Date.");
    dateInput?.focus();
    return;
  }
  const confirmMsg = dueDate
    ? `Update Due Date for this process in ${groupId} to ${dueDate}?`
    : `Clear Due Date for this process in ${groupId}?`;
  if (!confirmWorkflowAction(confirmMsg)) {
    return;
  }
  try {
    await fetchJson(
      `/api/request-groups/${encodeURIComponent(groupId)}/processes/${encodeURIComponent(requestId)}/due-date`,
      {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({dueDate, note}),
      }
    );
    alert("Process Due Date updated.");
    await refreshRequestAfterManage(groupId);
  } catch (error) {
    alert(error.message);
  }
}

async function saveProcessSpecs(groupId, requestId, panelId, noteId) {
  if (role !== "owner") return;
  const panel = document.getElementById(panelId);
  if (!panel) return;
  const items = [...panel.querySelectorAll(".spec-editor-row")].map(row => {
    const entry = {DataCode: row.dataset.dataCode || ""};
    row.querySelectorAll("[data-spec-field]").forEach(input => {
      entry[input.dataset.specField] = input.value.trim();
    });
    return entry;
  });
  const note = document.getElementById(noteId)?.value?.trim() || "";
  if (!items.length) return;
  try {
    await fetchJson(
      `/api/request-groups/${encodeURIComponent(groupId)}/processes/${encodeURIComponent(requestId)}/specs`,
      {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({items, note}),
      }
    );
    alert("Specifications updated.");
    await refreshRequestAfterManage(groupId);
  } catch (error) {
    alert(error.message);
  }
}

function renderProcessTemplateEditorParts(group, process) {
  const safeId = String(process.request_id || "").replaceAll(/[^A-Za-z0-9_-]/g, "_");
  const panelId = `templateEditor-${safeId}`;
  const listId = `templateEditorList-${safeId}`;
  const noteId = `templateEditorNote-${safeId}`;
  const uploadNameId = `templateUploadName-${safeId}`;
  const uploadFileId = `templateUploadFile-${safeId}`;
  const selectedIds = Array.isArray(process.selected_templates)
    ? process.selected_templates.map(item => String(item.id || "").trim()).filter(Boolean)
    : (process.template_profile ? [String(process.template_profile).trim().toUpperCase()] : []);
  const buttonHtml = `<button type="button" onclick="toggleProcessTemplateEditor(${J(group.group_id)}, ${J(process.request_id)}, ${J(group.product_code)}, ${J(process.process_code)}, ${J(selectedIds)})">Manage Templates</button>`;
  const panelHtml = `
    <div id="${E(panelId)}" class="template-editor-panel hide"
      data-product-code="${E(group.product_code)}"
      data-process-code="${E(process.process_code)}"
      data-process-name="${E(process.process_name)}"
      data-request-id="${E(process.request_id)}"
      data-selected-ids="${E(JSON.stringify(selectedIds))}">
      <h4>Manage Templates — ${E(process.process_name)}</h4>
      <div id="${E(listId)}" class="template-editor-list"><div class="muted">Loading templates...</div></div>
      <div class="template-editor-upload">
        <input id="${E(uploadNameId)}" type="text" maxlength="120" placeholder="Optional template name">
        <input id="${E(uploadFileId)}" type="file" multiple accept=".xlsx,.xlsm">
        <button type="button" onclick="uploadAndAttachProcessTemplate(${J(group.group_id)}, ${J(process.request_id)}, ${J(group.product_code)}, ${J(process.process_code)})">Upload &amp; Attach</button>
      </div>
      <label class="request-note-label" for="${E(noteId)}">
        Template Change Reason (optional)
        <input id="${E(noteId)}" type="text" maxlength="500" placeholder="Optional reason for updating templates">
      </label>
      <div class="actions">
        <button type="button" onclick="toggleProcessSpecEditor(${J(panelId)}, false)">Cancel</button>
        <button type="button" class="primary" onclick="saveProcessTemplates(${J(group.group_id)}, ${J(process.request_id)})">Save Templates</button>
      </div>
    </div>
  `;
  return {buttonHtml, panelHtml};
}

function renderProcessTemplateEditor(group, process) {
  const {buttonHtml, panelHtml} = renderProcessTemplateEditorParts(group, process);
  return `
    <div class="actions" style="margin-top:8px">
      ${buttonHtml}
    </div>
    ${panelHtml}
  `;
}

async function toggleProcessTemplateEditor(groupId, requestId, productCode, processCode, selectedIds = []) {
  const safeId = String(requestId || "").replaceAll(/[^A-Za-z0-9_-]/g, "_");
  const panel = document.getElementById(`templateEditor-${safeId}`);
  const listEl = document.getElementById(`templateEditorList-${safeId}`);
  if (!panel || !listEl) return;
  const opening = panel.classList.contains("hide");
  panel.classList.toggle("hide");
  if (!opening) return;

  listEl.innerHTML = '<div class="muted">Loading templates...</div>';
  try {
    const data = await fetchJson("/api/admin/process-templates", {cache: "no-store"});
    const prodKey = String(productCode || "").trim().toLowerCase();
    const procKey = String(processCode || "").trim().toLowerCase();
    const selectedSet = new Set((Array.isArray(selectedIds) ? selectedIds : []).map(v => String(v || "").trim()));
    const uploaded = (Array.isArray(data?.templates) ? data.templates : []).filter(
      item => String(item.productCode || "").trim().toLowerCase() === prodKey
        && String(item.processCode || "").trim().toLowerCase() === procKey
    );
    const fixedSelected = (Array.isArray(data?.fixedProfiles) ? data.fixedProfiles : []).filter(
      fp => selectedSet.has(String(fp.code || "").trim()) || selectedSet.has(String(fp.code || "").trim().toUpperCase())
    );

    const rows = [
      ...fixedSelected.map(fp => ({
        id: String(fp.code),
        label: fp.label || fp.code,
        fileName: fp.fileName || "",
        kind: "fixed",
      })),
      ...uploaded.map(tpl => ({
        id: String(tpl.templateId || "LEGACY"),
        label: tpl.templateName || tpl.fileName || tpl.templateId || "LEGACY",
        fileName: tpl.fileName || "",
        kind: "uploaded",
      })),
    ];

    if (!rows.length) {
      listEl.innerHTML = '<div class="muted">No templates uploaded for this process yet. Upload .xlsx / .xlsm below.</div>';
      return;
    }
    listEl.innerHTML = `<div class="combined-template-checkbox-list">${rows.map(item => {
      const checked = selectedSet.has(item.id) || (item.kind === "fixed" && selectedSet.has(item.id.toUpperCase()));
      const previewOpts = {
        productCode,
        processCode,
        processName: panel.dataset.processName || processCode,
        requestId,
        templateProfile: item.kind === "fixed" ? item.id : "",
        templateId: item.kind === "uploaded" ? item.id : "",
      };
      return `
        <label class="combined-template-option">
          <input type="checkbox" class="template-editor-check" value="${E(item.id)}"${checked ? " checked" : ""}>
          <span>${E(item.label)}${item.fileName && item.fileName !== item.label ? ` <small class="muted">(${E(item.fileName)})</small>` : ""}</span>
          <button type="button" class="combined-template-mini-preview"
            onclick="event.stopPropagation();openProcessTemplatePreview(${J(previewOpts)})">Preview</button>
        </label>
      `;
    }).join("")}</div>`;
  } catch (error) {
    listEl.innerHTML = `<div class="system-message">${E(error.message || "Unable to load templates.")}</div>`;
  }
}

async function uploadAndAttachProcessTemplate(groupId, requestId, productCode, processCode) {
  if (role !== "owner") return;
  const safeId = String(requestId || "").replaceAll(/[^A-Za-z0-9_-]/g, "_");
  const fileInput = document.getElementById(`templateUploadFile-${safeId}`);
  const nameInput = document.getElementById(`templateUploadName-${safeId}`);
  const noteInput = document.getElementById(`templateEditorNote-${safeId}`);
  const listEl = document.getElementById(`templateEditorList-${safeId}`);
  const files = [...(fileInput?.files || [])];
  if (!files.length) {
    alert("Choose one or more .xlsx or .xlsm template files to upload.");
    return;
  }
  const formData = new FormData();
  formData.append("productCode", productCode);
  formData.append("processCode", processCode);
  formData.append("multi", "1");
  if (nameInput?.value.trim()) {
    formData.append("templateName", nameInput.value.trim());
  }
  files.forEach(file => formData.append("files", file));
  try {
    const uploadResult = await fetchJson("/api/admin/process-templates", {
      method: "POST",
      body: formData,
    });
    const newIds = (Array.isArray(uploadResult?.templates) ? uploadResult.templates : [])
      .map(tpl => String(tpl.templateId || "").trim())
      .filter(Boolean);
    const domChecks = listEl ? [...listEl.querySelectorAll(".template-editor-check")] : [];
    let existingChecked = [];
    if (domChecks.length) {
      existingChecked = domChecks.filter(el => el.checked).map(el => String(el.value || "").trim()).filter(Boolean);
    } else {
      try {
        const panel = document.getElementById(`templateEditor-${safeId}`);
        const initial = JSON.parse(panel?.dataset?.selectedIds || "[]");
        if (Array.isArray(initial)) existingChecked = initial.map(v => String(v || "").trim()).filter(Boolean);
      } catch {}
    }
    const mergedIds = [...new Set([...existingChecked, ...newIds])];
    await fetchJson(
      `/api/request-groups/${encodeURIComponent(groupId)}/processes/${encodeURIComponent(requestId)}/templates`,
      {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({
          templateIds: mergedIds,
          note: noteInput?.value?.trim() || "",
        }),
      }
    );
    alert(`${files.length} template(s) uploaded and attached.`);
    await refreshRequestAfterManage(groupId);
  } catch (error) {
    alert(error.message);
  }
}

async function saveProcessTemplates(groupId, requestId) {
  if (role !== "owner") return;
  const safeId = String(requestId || "").replaceAll(/[^A-Za-z0-9_-]/g, "_");
  const listEl = document.getElementById(`templateEditorList-${safeId}`);
  const noteInput = document.getElementById(`templateEditorNote-${safeId}`);
  if (!listEl) return;
  const templateIds = [...listEl.querySelectorAll(".template-editor-check:checked")]
    .map(el => String(el.value || "").trim())
    .filter(Boolean);
  const note = noteInput?.value?.trim() || "";
  try {
    await fetchJson(
      `/api/request-groups/${encodeURIComponent(groupId)}/processes/${encodeURIComponent(requestId)}/templates`,
      {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({templateIds, note}),
      }
    );
    alert("Templates updated.");
    await refreshRequestAfterManage(groupId);
  } catch (error) {
    alert(error.message);
  }
}

async function updateProcessExcelRequired(groupId, requestId, targetId = "work") {
  if (role !== "owner") return;
  const checkbox = document.getElementById(`ownerExcelReq-${requestId}`);
  if (!checkbox) return;
  const requiresExcel = Boolean(checkbox.checked);
  try {
    await fetchJson(
      `/api/request-groups/${encodeURIComponent(groupId)}/processes/${encodeURIComponent(requestId)}/excel-required`,
      {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({requiresExcel}),
      }
    );
    await refreshRequestAfterManage(groupId);
  } catch (error) {
    alert(error.message);
    await openRequestGroup(groupId, targetId);
  }
}

let currentGroupOperatorIds = [];

async function loadGroupOperatorEditor(group) {
  const container = document.getElementById("groupOperatorEditor");
  if (!container) return;
  currentGroupOperatorIds = Array.isArray(group?.assigned_operator_user_ids)
    ? group.assigned_operator_user_ids.map(Number).filter(Number.isInteger)
    : [];
  const selected = new Set(currentGroupOperatorIds);
  try {
    const operators = await loadActiveOperators();
    if (!operators.length) {
      container.innerHTML = '<span class="muted">No active Operators available.</span>';
      return;
    }
    container.innerHTML = operators.map(operator => {
      const id = Number(operator.user_id);
      const checked = selected.has(id) ? " checked" : "";
      const label = operator.display_name || operator.username || "";
      return `
        <label>
          <input type="checkbox" class="group-operator-check" value="${id}"${checked}>
          <span>${E(label)}</span>
        </label>
      `;
    }).join("");
  } catch (error) {
    container.innerHTML = `<span class="muted">${E(error.message || "Unable to load Operators.")}</span>`;
  }
}

async function updateRequestGroupOperators(groupId) {
  if (role !== "owner") return;
  const operatorUserIds = [...document.querySelectorAll(".group-operator-check:checked")]
    .map(input => Number(input.value))
    .filter(Number.isInteger);
  if (!operatorUserIds.length) {
    alert("Select at least one active Operator.");
    return;
  }
  if (!confirmWorkflowAction(`Update assigned Operators for ${groupId}?`)) {
    return;
  }
  try {
    await fetchJson(
      `/api/request-groups/${encodeURIComponent(groupId)}/operators`,
      {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({
          operatorUserIds,
          expectedOperatorUserIds: currentGroupOperatorIds,
        }),
      }
    );
    alert("Assigned Operators updated.");
    await refreshRequestAfterManage(groupId);
  } catch (error) {
    alert(error.message);
  }
}

async function refreshRequestAfterManage(groupId) {
  if (typeof refreshWorkflowTabCounts === "function") {
    refreshWorkflowTabCounts();
  }
  if (document.getElementById("requestHistoryLayout")) {
    const status = navigationState?.listStatus || "";
    const listButton = typeof findRequestListButton === "function"
      ? findRequestListButton(status)
      : null;
    await listRequestGroups(status, listButton, false, groupId, true);
    return;
  }
  await openRequestGroup(groupId);
}

async function updateRequestGroupPriority(groupId, expectedPriority = "") {
  if (role !== "owner") return;
  const select = document.getElementById("ownerPrioritySelect");
  const noteInput = document.getElementById("ownerPriorityNote");
  const priority = select?.value?.trim() || "";
  const note = noteInput?.value?.trim() || "";
  if (!["High", "Medium", "Low"].includes(priority)) {
    alert("Choose a valid Priority.");
    select?.focus();
    return;
  }
  if (!confirmWorkflowAction(`Update Priority for ${groupId} to ${priority}?`)) {
    return;
  }
  try {
    await fetchJson(
      `/api/request-groups/${encodeURIComponent(groupId)}/priority`,
      {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({priority, note, expectedPriority}),
      }
    );
    alert("Priority updated.");
    await refreshRequestAfterManage(groupId);
  } catch (error) {
    alert(error.message);
  }
}

async function updateRequestGroupDueDate(groupId) {
  if (role !== "owner") return;
  const dateInput = document.getElementById("ownerDueDateInput");
  const noteInput = document.getElementById("ownerDueDateNote");
  const dueDate = dateInput?.value?.trim() || "";
  const note = noteInput?.value?.trim() || "";
  if (!/^\d{4}-\d{2}-\d{2}$/.test(dueDate)) {
    alert("Choose a valid Completed Date.");
    dateInput?.focus();
    return;
  }
  if (!confirmWorkflowAction(`Update Completed Date for ${groupId} to ${dueDate}?`)) {
    return;
  }
  try {
    await fetchJson(
      `/api/request-groups/${encodeURIComponent(groupId)}/due-date`,
      {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({dueDate, note}),
      }
    );
    alert("Completed Date updated.");
    await refreshRequestAfterManage(groupId);
  } catch (error) {
    alert(error.message);
  }
}

function ownerRequestCancelForm(group) {
  if (role !== "owner") return "";
  const processes = group.processes || [];
  const hasOpenWork = processes.length
    ? processes.some(process => !["APPROVED", "CANCELLED"].includes(process.status))
    : !["APPROVED", "CANCELLED"].includes(group.status);
  if (!hasOpenWork) return "";
  return `
    <section class="panel">
      <h3>Cancel Request</h3>
      <label class="request-note-label" for="ownerCancelNote">
        Cancellation Reason
        <input id="ownerCancelNote" type="text" maxlength="1000"
          placeholder="Required when cancelling this request">
      </label>
      <div class="actions">
        <button type="button" class="danger" onclick="cancelRequestGroup(${J(group.group_id)})">Cancel Request</button>
      </div>
    </section>
  `;
}

async function cancelRequestGroup(groupId) {
  if (role !== "owner") return;
  const noteInput = document.getElementById("ownerCancelNote");
  const note = noteInput?.value.trim() || "";
  if (!note) {
    alert("A cancellation reason is required.");
    noteInput?.focus();
    return;
  }
  if (!confirmWorkflowAction(`Cancel request ${groupId}? This marks open work as Cancelled.`)) return;
  try {
    await fetchJson(`/api/request-groups/${encodeURIComponent(groupId)}/cancel`, {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({note}),
    });
    alert("Request cancelled.");
    await refreshRequestAfterManage(groupId);
  } catch (error) {
    alert(error.message);
  }
}

function confirmWorkflowAction(message) {
  if (typeof window !== "undefined" && typeof window.confirm === "function") {
    return window.confirm(message);
  }
  if (typeof confirm === "function") {
    return confirm(message);
  }
  return true;
}

function ownerRequestReviewActions(group) {
  const processes = group.processes || [];
  if (role === "owner" && group.waiting_for_process_submissions) {
    return '<section class="panel"><h3>Review Request</h3><p>Waiting for the remaining processes to be submitted.</p></section>';
  }
  const pendingReviewProcesses = processes.filter(
    process => process.status === "PENDING_REVIEW"
  );
  const hasExcelPending = pendingReviewProcesses.some(
    process => process.requires_excel !== false && process.requires_excel !== 0
  );
  const hasSubmittedExcel = pendingReviewProcesses.some(
    process => process.submission_id && process.submission_status === "SUBMITTED"
  );
  if (
    role !== "owner"
    || !processes.length
    || !pendingReviewProcesses.length
    || (hasExcelPending && !hasSubmittedExcel)
    || processes.some(process =>
      !["PENDING_REQUEST", "PENDING_REVIEW", "APPROVED", "REJECTED"].includes(process.status)
    )
  ) {
    return "";
  }
  return `
    <section class="panel">
      <h3>Review Request</h3>
      <label class="request-note-label" for="ownerReviewNote">
        Review Comment / Rejection Reason
        <textarea id="ownerReviewNote" maxlength="1000" rows="3"
          placeholder="Required when rejecting a request"></textarea>
      </label>
      <div class="actions">
        <button class="workflow-reject" type="button" onclick="reviewRequestGroup(${J(group.group_id)}, 'REJECTED', this)">Reject</button>
        <button class="primary workflow-approve" type="button" onclick="reviewRequestGroup(${J(group.group_id)}, 'APPROVED', this)">Approve Request</button>
      </div>
    </section>
  `;
}

async function reviewRequestGroup(groupId, decision, button) {
  if (role !== "owner" || button?.disabled || !["APPROVED", "REJECTED"].includes(decision)) return;
  const noteInput = document.getElementById("ownerReviewNote");
  let note = noteInput?.value?.trim() || "";
  if (decision === "REJECTED" && !note) {
    if (noteInput) {
      alert("A rejection reason is required.");
      noteInput.focus();
      return;
    }
    const promptValue = typeof window !== "undefined" && typeof window.prompt === "function"
      ? window.prompt("Enter a reason for rejecting this request:")
      : "";
    if (promptValue === null) return;
    note = promptValue.trim();
    if (!note) {
      alert("A rejection reason is required.");
      return;
    }
  }
  if (decision === "REJECTED" && !confirmWorkflowAction(`Reject request ${groupId}?`)) {
    return;
  }

  const buttons = button?.parentElement.querySelectorAll("button") || [];
  buttons.forEach(action => { action.disabled = true; });
  try {
    await fetchJson(
      `/api/request-groups/${encodeURIComponent(groupId)}/review`,
      {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({decision, note}),
      }
    );
    if (decision === "REJECTED") alert("Request rejected.");
    if (typeof refreshWorkflowTabCounts === "function") {
      refreshWorkflowTabCounts();
    }
    const drawer = button?.closest("dialog");
    if (!button || (button.isConnected && (!drawer || drawer.open))) {
      await openRequestGroup(groupId);
    }
  } catch (error) {
    alert(error.message);
  } finally {
    buttons.forEach(action => { action.disabled = false; });
  }
}

function processSubmitButtonId(requestId) {
  const safeRequestId = String(requestId).replaceAll(/[^a-zA-Z0-9_-]/g, "-");
  return `process-submit-button-${safeRequestId}`;
}

function updateProcessSubmitButton(requestId, activeUploadedIds = null) {
  if (Array.isArray(activeUploadedIds)) {
    const cleanIds = activeUploadedIds.filter(Boolean);
    if (cleanIds.length) {
      currentCombinedActiveSubmissionIds[requestId] = cleanIds;
    } else {
      delete currentCombinedActiveSubmissionIds[requestId];
    }
  }
  const button = document.getElementById(processSubmitButtonId(requestId));
  if (!button) return;
  const requiresExcel = button.dataset?.requiresExcel !== "0";
  const uploadedIds = currentCombinedActiveSubmissionIds[requestId] || [];
  button.disabled = requiresExcel && uploadedIds.length === 0;
}

async function submitCombinedProcess(groupId, requestId, processName, requiresExcel, targetId = "") {
  const uploadedIds = currentCombinedActiveSubmissionIds[requestId] || [];
  if (requiresExcel && !uploadedIds.length) {
    alert("Upload a file for this process before submitting.");
    return;
  }
  const label = processName || requestId;
  const confirmMessage = requiresExcel
    ? `Submit process "${label}" for review?`
    : `Submit process "${label}" for review without an Excel file?`;
  if (!confirmWorkflowAction(confirmMessage)) {
    return;
  }
  const button = document.getElementById(processSubmitButtonId(requestId));
  const drawer = button?.closest?.("dialog");
  if (button) button.disabled = true;
  try {
    const result = await fetchJson(
      `/api/request-groups/${encodeURIComponent(groupId)}/processes/${encodeURIComponent(requestId)}/submit`,
      {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify(requiresExcel ? {expectedSubmissionIds: uploadedIds} : {}),
      }
    );
    if (typeof refreshWorkflowTabCounts === "function") {
      refreshWorkflowTabCounts();
    }
    alert(
      result?.remainingProcessCount === 0
        ? "Process submitted. All processes are now ready for Owner review."
        : "Process submitted for review."
    );
    if (!button || (button.isConnected !== false && (!drawer || drawer.open))) {
      await openRequestGroup(groupId, targetId || null);
    }
  } catch (error) {
    if (button) {
      const stillRequiresExcel = button.dataset?.requiresExcel !== "0";
      const currentIds = currentCombinedActiveSubmissionIds[requestId] || [];
      button.disabled = stillRequiresExcel && currentIds.length === 0;
    }
    alert(error.message);
    if (
      /refresh|newer file|removed|changed|not waiting/i.test(String(error?.message || ""))
      && (!button || (button.isConnected !== false && (!drawer || drawer.open)))
    ) {
      await openRequestGroup(groupId, targetId || null);
    }
  }
}

function updateCombinedSubmitButton() {
  const button = document.getElementById("combined-submit-button");
  if (!button) return;
  if (!currentCombinedRequestIds.length) {
    button.disabled = false;
    button.textContent = "Submit Request";
    return;
  }
  const readyCount = currentCombinedRequestIds.filter(
    requestId => currentCombinedSubmissionIds[requestId]
  ).length;
  button.disabled = readyCount === 0 && !currentCombinedHasSubmittedWorkbook;
  button.textContent = readyCount === currentCombinedRequestIds.length
    ? "Submit Request"
    : `Submit Request (${readyCount}/${currentCombinedRequestIds.length} files ready)`;
}

async function submitCombinedRequestFiles(groupId, targetId = "") {
  const readyCount = currentCombinedRequestIds.filter(
    requestId => currentCombinedSubmissionIds[requestId]
  ).length;
  if (currentCombinedRequestIds.length > 0 && readyCount === 0 && !currentCombinedHasSubmittedWorkbook) {
    alert("Upload a file for at least one process before submitting.");
    return;
  }
  const expectedSubmissionIds = Object.fromEntries(
    currentCombinedRequestIds
      .filter(requestId => currentCombinedSubmissionIds[requestId])
      .map(requestId => [requestId, currentCombinedSubmissionIds[requestId]])
  );
  const confirmMessage = currentCombinedRequestIds.length > 0
    && readyCount < currentCombinedRequestIds.length
    ? `Submit Request ${groupId} for review? ${readyCount} of ${currentCombinedRequestIds.length} open Excel-required processes have files. The rest will be submitted without files.`
    : `Submit Request ${groupId} for review?`;
  if (!confirmWorkflowAction(confirmMessage)) {
    return;
  }

  try {
    await fetchJson(
      `/api/request-groups/${encodeURIComponent(groupId)}/submit`,
      {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({expectedSubmissionIds}),
      }
    );
    alert("Request submitted for review.");
    currentCombinedSubmissionIds = {};
    if (typeof refreshWorkflowTabCounts === "function") {
      refreshWorkflowTabCounts();
    }
    await listRequestGroups(
      "PENDING_REVIEW",
      findRequestListButton("PENDING_REVIEW")
    );
  } catch (error) {
    alert(error.message);
    if (/refresh|newer file|changed/i.test(String(error?.message || ""))) {
      await openRequestGroup(groupId, targetId);
    }
  }
}

async function completeRequestWithoutExcel(requestId, groupId) {
  if (!confirmWorkflowAction(`Mark ${requestId} complete without uploading an Excel file?`)) {
    return;
  }
  try {
    await fetchJson(
      `/api/requests/${encodeURIComponent(requestId)}/complete-without-excel`,
      {method: "POST"}
    );
    if (typeof refreshWorkflowTabCounts === "function") {
      refreshWorkflowTabCounts();
    }
    await openRequestGroup(groupId);
  } catch (error) {
    alert(error.message);
  }
}

function adminGroupStatusEditor(group) {
  const statuses = [
    "PENDING_REQUEST",
    "ASSIGNED",
    "PENDING_REVIEW",
    "APPROVED",
    "REJECTED",
    "CANCELLED",
  ];
  return `
    <section class="admin-status-panel">
      <h3>Request Status</h3>
      <div class="form-grid">
        <label>Current Status
          <input value="${escapeHtml(group.status)}" disabled>
        </label>
        <label>New Status
          <select id="adminGroupNewStatus">
            ${statuses.map(status => `
              <option value="${status}" ${group.status === status ? "selected" : ""}>
                ${E(workflowStatusLabel(status))}
              </option>
            `).join("")}
          </select>
        </label>
        <label class="full">Change Note
          <input id="adminGroupStatusNote" value="Status updated by Administrator.">
        </label>
      </div>
      <div class="actions">
        <button class="primary" type="button" onclick="adminUpdateRequestGroupStatus(${J(group.group_id)}, ${J(group.status)}, ${Boolean(group.is_single_request)})">
          Update Status
        </button>
      </div>
    </section>
  `;
}

async function adminUpdateRequestGroupStatus(groupId, expectedStatus, isSingleRequest = false) {
  const newStatus = document.getElementById("adminGroupNewStatus")?.value;
  const note = document.getElementById("adminGroupStatusNote")?.value.trim();
  if (!newStatus || !note) {
    alert("Select a status and enter a change note.");
    return;
  }
  const url = isSingleRequest
    ? `/api/admin/requests/${encodeURIComponent(groupId)}/status`
    : `/api/admin/request-groups/${encodeURIComponent(groupId)}/status`;
  try {
    const result = await fetchJson(
      url,
      {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({newStatus, note, expectedStatus}),
      }
    );
    alert(result.message || "Request status updated.");
    if (typeof refreshWorkflowTabCounts === "function") {
      refreshWorkflowTabCounts();
    }
    await openRequestGroup(groupId);
  } catch (error) {
    alert(error.message);
  }
}
