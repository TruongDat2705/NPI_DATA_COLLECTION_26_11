function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

function serializeJsAttr(value) {
  if (typeof J === "function") return J(value);
  return escapeHtml(JSON.stringify(value ?? ""));
}

function adminStatusEditor(requestData) {
  const statuses = [
    "PENDING_REQUEST",
    "ASSIGNED",
    "PENDING_REVIEW",
    "APPROVED",
    "REJECTED",
    "CANCELLED",
  ];
  return `<div class="admin-status-panel"><h3>Administrator Status Override</h3><div class="form-grid"><label>Current Status<input value="${escapeHtml(workflowStatusLabel(requestData.status))}" disabled></label><label>New Status<select id="adminNewStatus">${statuses.map(status => `<option value="${status}" ${requestData.status === status ? "selected" : ""}>${escapeHtml(workflowStatusLabel(status))}</option>`).join("")}</select></label></div><div class="muted">This override changes the request status; it does not replace Owner review or the submission approval process.</div><div class="actions"><button class="primary" onclick="adminUpdateRequestStatus()">Update Status</button></div></div>`;
}

const OWNER_REQUEST_NOTE_PREFIX = "Owner note: ";

function requestNoteForm(requestId, isGroup = false, targetId = null) {
  if (role !== "owner" || !requestId) return "";
  return `
    <form class="request-note-form" id="requestNoteComposer" data-request-id="${escapeHtml(requestId)}"
      onsubmit="event.preventDefault(); addRequestNote(this, ${isGroup}, ${serializeJsAttr(targetId)})">
      <textarea name="note" aria-label="Note for this request" maxlength="1000" rows="2"
        placeholder="Write a note" required></textarea>
      <button type="submit" class="primary">Add Note</button>
      <div class="request-note-feedback" role="status"></div>
    </form>
  `;
}

function requestNoteSection(note, events = [], form = "") {
  const content = String(note || "").trim();
  const addedNotes = (events || [])
    .filter(event => String(event.note || "").startsWith(OWNER_REQUEST_NOTE_PREFIX))
    .sort((a, b) => new Date(a.changed_at) - new Date(b.changed_at) || a.id - b.id);
  if (!content && !addedNotes.length && !form) return "";
  return `
    <section class="panel request-note-panel request-notes" aria-label="Request notes">
      <h3>Notes</h3>
      ${content ? `<div class="request-note-content">${escapeHtml(content)}</div>` : ""}
      ${addedNotes.length ? `<ol class="request-note-list" role="list">
        ${addedNotes.map(event => `
          <li>
            <time datetime="${escapeHtml(event.changed_at)}">${escapeHtml(formatSubmissionTimestamp(event.changed_at))}</time>
            <div class="request-note-content">${escapeHtml(event.note.slice(OWNER_REQUEST_NOTE_PREFIX.length))}</div>
          </li>
        `).join("")}
      </ol>` : ""}
      ${form}
    </section>
  `;
}

async function addRequestNote(form, isGroup, targetId) {
  if (role !== "owner") return;
  const requestId = form.dataset.requestId;
  const input = form.elements.note;
  const button = form.querySelector('button[type="submit"]');
  const feedback = form.querySelector('[role="status"]');
  if (button.disabled) return;
  const note = input.value.trim();
  if (!note) {
    feedback.textContent = "Enter a note before adding it.";
    input.focus();
    return;
  }
  button.disabled = true;
  feedback.textContent = "";
  try {
    const resource = isGroup ? "request-groups" : "requests";
    const result = await fetchJson(
      `/api/${resource}/${encodeURIComponent(requestId)}/notes`,
      {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({note}),
      }
    );
    const drawer = form.closest("dialog");
    if (!form.isConnected || (drawer && !drawer.open)) return;
    if (isGroup) {
      await openRequestGroup(requestId, targetId);
    } else {
      await openRequest(requestId);
    }
    const currentForm = document.getElementById("requestNoteComposer");
    if (currentForm?.dataset.requestId === requestId) {
      currentForm.elements.note.focus();
      currentForm.querySelector('[role="status"]').textContent = result.message || "Note added to the request.";
    }
  } catch (error) {
    feedback.textContent = error.message;
  } finally {
    button.disabled = false;
  }
}

function requestTimelineSection(events) {
  if (!Array.isArray(events) || !events.length) {
    return '<section class="panel request-timeline-panel"><h3>Request Timeline</h3><div class="empty">No timeline events.</div></section>';
  }
  return `
    <section class="panel request-timeline-panel">
      <h3>Request Timeline</h3>
      <ol class="request-timeline-list">
        ${events.map(event => {
          const statusChanged = event.old_status !== event.new_status;
          const isOwnerNote = String(event.note || "").startsWith(OWNER_REQUEST_NOTE_PREFIX);
          const title = isOwnerNote
            ? "Owner note"
            : statusChanged
              ? `${event.old_status || "Created"} → ${event.new_status}`
              : "Request updated";
          const note = isOwnerNote
            ? event.note.slice(OWNER_REQUEST_NOTE_PREFIX.length)
            : event.note;
          return `
            <li>
              <b>${escapeHtml(title.replaceAll("_", " "))}</b>
              <small class="muted">${escapeHtml(event.changed_by || "System")} · ${escapeHtml(formatActivityDate(event.changed_at))}</small>
              ${note ? `<div class="request-timeline-note">${escapeHtml(note)}</div>` : ""}
            </li>
          `;
        }).join("")}
      </ol>
    </section>
  `;
}

function operatorTransferPanel(requestData) {
  if (
    (role !== "owner" && role !== "admin")
    || requestData?.request_group_id
    || ["APPROVED", "CANCELLED"].includes(requestData?.status)
  ) {
    return "";
  }
  return `
    <section class="panel">
      <h3>Transfer Operator</h3>
      <div class="controls">
        <select id="requestOperatorSelect" aria-label="Select Operator">
          <option value="">Loading active Operators...</option>
        </select>
        <button type="button" class="primary" onclick="transferRequestOperator()">Transfer Request</button>
      </div>
      <div class="muted">The current Operator will be notified and the reassignment will be recorded.</div>
    </section>
  `;
}

async function loadRequestOperators(requestData) {
  const select = document.getElementById("requestOperatorSelect");
  if (!select) return;
  try {
    const result = await fetchJson("/api/operators", {
      cache: "no-store",
    });
    const operators = result.operators || [];
    select.innerHTML = operators.length
      ? operators.map(operator => `
          <option value="${Number(operator.user_id)}" ${Number(operator.user_id) === Number(requestData.assigned_operator_user_id) ? "selected" : ""}>
            ${escapeHtml(operator.display_name || operator.username)}
          </option>
        `).join("")
      : '<option value="">No active Operators available</option>';
  } catch (error) {
    select.innerHTML = '<option value="">Unable to load Operators</option>';
    alert(error.message);
  }
}

async function transferRequestOperator() {
  const select = document.getElementById("requestOperatorSelect");
  if (!select?.value || !currentRequest) {
    alert("Select an active Operator.");
    return;
  }
  try {
    const result = await fetchJson(
      `/api/requests/${encodeURIComponent(currentRequest.request_id)}/assign-operator`,
      {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({
          operatorUserId: Number(select.value),
          expectedOperatorUserId: currentRequest.assigned_operator_user_id ?? null,
        }),
      }
    );
    alert(result.message || "Request transferred.");
    await openRequest(currentRequest.request_id);
  } catch (error) {
    alert(error.message);
  }
}

async function adminUpdateRequestStatus() {
  if (role !== "admin" || !currentRequest) return;
  const newStatus = document.getElementById("adminNewStatus").value;
  const note = "Status updated by Administrator.";
  try {
    const result = await fetchJson(
      `/api/admin/requests/${encodeURIComponent(currentRequest.request_id)}/status`,
      {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({
        newStatus,
        note,
        expectedStatus: currentRequest.status,
      }),
    });
    alert(result.message || "Request status updated.");
    await openRequest(currentRequest.request_id);
  } catch (error) {
    alert(error.message);
  }
}

function combinedRequestSection(group) {
  return `
    <section class="panel">
      <h3>Processes in Request</h3>
      <div class="muted">
        ${E(group.group_name)} · ${group.processes.length} process(es)
      </div>
      <div class="accordion">
        ${group.processes.map(process => `
          <article>
            <div class="process-head">
              <span class="name">
                ${escapeHtml(process.process_order)}. ${E(process.process_name)}
              </span>
            </div>
            <div class="body">
              ${dataTable(process.items)}
            </div>
          </article>
        `).join("")}
      </div>
    </section>
  `;
}

async function openRequest(
  requestId,
  source = null
) {
  if (typeof resetPreviewState === "function") resetPreviewState();
  if (source) {
    navigationState.source = source;
  }

  navigationState.requestId =
    requestId;

  const work = document.getElementById(
    "work"
  );

  try {
    const requestData =
      await fetchJson(
        "/api/requests/"
        + encodeURIComponent(requestId)
      );

    if (requestData.request_group_id && typeof openRequestGroup === "function") {
      return openRequestGroup(requestData.request_group_id);
    }

    currentRequest = requestData;

    const latestSubmission = (
      requestData.submissions?.[0]
    );
    const processSettings = requestData.request_group?.processes?.find(
      process => process.request_id === requestData.request_id
    );
    const excelRequired = processSettings
      ? processSettings.requires_excel !== 0
      : true;

    const requestedItems = (
      requestData.items || []
    ).map(item => ({
      DataCode: item.data_code,
      DataName: item.data_name,
      DataType: item.data_type,
      SampleLevel:
        item.sample_level,
      SampleSize:
        item.sample_size,
      LSL: item.lsl,
      Target: item.target,
      USL: item.usl,
      ExpectedValue:
        item.expected_value,
      StandardUnit:
        item.standard_unit,
    }));

    const readySubmissionId = (
      latestSubmission?.status === "UPLOADED"
        ? latestSubmission.submission_id
        : ""
    );

    const activeSubmissionsList = Array.isArray(requestData.submissions) && requestData.submissions.length
      ? requestData.submissions
      : (latestSubmission ? [latestSubmission] : []);
    const processTemplateArea = (
      excelRequired
      && requestData.product_code
      && requestData.process_code
      && typeof processTemplateDownloadArea === "function"
    )
      ? processTemplateDownloadArea(
          requestData.request_id,
          requestData.product_code,
          requestData.process_code,
          requestData.template_profile || "",
          requestData.selected_templates || null,
          activeSubmissionsList
        )
      : "";

    const showStoredSubmissionActions = (
      (role !== "admin"
        && (role !== "owner" || latestSubmission?.status === "SUBMITTED"))
      && latestSubmission
    );
    const canRemoveSingleSub = role === "operator"
      && ["PENDING_REQUEST", "REJECTED", "PENDING_REVIEW"].includes(requestData.status);
    const canCommentSingleSub = role === "owner" && requestData.can_edit_request !== false;

    const submissionActions = `
      ${excelRequired && (role === "operator" || role === "admin" || latestSubmission?.status === "SUBMITTED")
        ? `
          <div id="${submissionActionsId(requestData.request_id)}" class="actions">
            ${showStoredSubmissionActions
              ? (typeof submissionFileListMarkup === "function" && (activeSubmissionsList.length > 1 || canRemoveSingleSub || canCommentSingleSub || activeSubmissionsList.some(s => (s?.comments || []).length > 0) || activeSubmissionsList[0]?.matched_template)
                  ? submissionFileListMarkup(
                      activeSubmissionsList,
                      requestData.request_id,
                      "uploadResult",
                      false,
                      canRemoveSingleSub,
                      {canReplace: canRemoveSingleSub, canCommentSubmitted: canCommentSingleSub},
                    )
                  : submissionActionButtons(latestSubmission.submission_id))
              : ""}
          </div>
        `
        : ""}
      ${latestSubmission && !canRemoveSingleSub
        && (role !== "owner" || latestSubmission.status === "SUBMITTED") ? `
        <div class="submission-trace">
          ${activeSubmissionsList.length > 1
            ? `${activeSubmissionsList.length} file(s) attached`
            : `File: ${E(latestSubmission.original_name || "-")} · Version ${E(latestSubmission.version ?? "-")} · Uploaded by ${E(latestSubmission.uploaded_by || "-")} · ${E(formatSubmissionTimestamp(latestSubmission.uploaded_at))}`}
        </div>
      ` : ""}
    `;
    const operatorUploadArea = canRemoveSingleSub && excelRequired
      ? uploadArea(requestData.request_id, "", false, Boolean(latestSubmission), readySubmissionId, submissionActions)
      : "";

    const rejectNoteSection = (
      requestData.status === "REJECTED"
      && String(requestData.review_note || "").trim()
        ? `<section class="panel reject-note rejection-notice-panel">
             <h3>Rejection Reason</h3>
             <div class="request-note-content">${escapeHtml(requestData.review_note.trim())}</div>
             ${requestData.reviewed_by ? `<small class="muted">Reviewed by ${escapeHtml(requestData.reviewed_by)}${requestData.reviewed_at ? ` · ${escapeHtml(formatSubmissionTimestamp(requestData.reviewed_at))}` : ""}</small>` : ""}
           </section>`
        : ""
    );

    const adminStatusSection = role === "admin"
      ? adminStatusEditor(requestData)
      : "";
    const notificationNavigation = (
      navigationState.source === "notification"
    );
    const operatorTransferSection = (
      role === "owner" && notificationNavigation
        ? ""
        : operatorTransferPanel(requestData)
    );

    const submissionRequiredNotice = (
      role === "owner"
      && excelRequired
      && requestData.status === "PENDING_REVIEW"
      && !latestSubmission
        ? `<div class="system-message"><b>Excel file required.</b><br>A submitted workbook is required before the Owner can approve or reject this Request.</div>`
        : ""
    );
    const completeWithoutExcelArea = (
      role === "operator"
      && !excelRequired
      && ["PENDING_REQUEST", "REJECTED"].includes(requestData.status)
        ? `<button type="button" class="primary"
             onclick="completeRequestWithoutExcel(${J(requestData.request_id)}, ${J(requestData.request_group.group_id)})">
             Complete Without Excel
           </button>`
        : ""
    );

    const ownerReviewActions = (
      role === "owner"
      && !notificationNavigation
      && requestData.status
        === "PENDING_REVIEW"
      && latestSubmission
        ? `
          <section class="panel">
            <h3>Review Request</h3>
            <label class="request-note-label" for="singleRequestReviewNote">
              Review Comment / Rejection Reason
              <textarea id="singleRequestReviewNote" maxlength="1000" rows="3"
                placeholder="Required when rejecting a request"></textarea>
            </label>
            <div class="actions">
              <button
                type="button"
                onclick="review('reject', this)"
              >
                Reject
              </button>

              <button
                type="button"
                class="primary workflow-approve"
                onclick="review('approve', this)"
              >
                Approve Request
              </button>
            </div>
          </section>
        `
        : ""
    );

    work.innerHTML = `
      <button
        type="button"
        onclick="goBackFromRequest()"
      >
        Back
      </button>

      <div class="cards">
        <div class="card">
          Request

          <b>
            ${E(requestData.request_id)}
          </b>
        </div>

        <div class="card">
          Product

          <b>
            ${escapeHtml(
              requestData.product_name && requestData.product_code && requestData.product_name !== requestData.product_code
                ? `${requestData.product_name} (${requestData.product_code})`
                : (requestData.product_name || requestData.product_code || "-")
            )}
          </b>
        </div>

        <div class="card">
          Process

          <b>
            ${escapeHtml(requestData.process_name)}
          </b>
        </div>

        <div class="card">
          Status

          <b style="font-size:14px">
            ${
              requestData.status
                ? escapeHtml(workflowStatusLabel(requestData.status))
                : "Unknown"
            }
          </b>
        </div>
        ${
          requestData.build
            ? `<div class="card">Build<b>${E(requestData.build)}</b></div>`
            : ""
        }
        ${
          requestData.priority
            ? `<div class="card">Priority<b>${E(requestData.priority)}</b></div>`
            : ""
        }
        ${
          requestData.request_group
            ? `<div class="card">
                 Combined Group
                 <b style="font-size:14px">${E(requestData.request_group.group_id)}</b>
               </div>`
            : ""
        }
      </div>

      ${requestNoteSection(requestData.note, requestData.timeline, requestNoteForm(requestData.request_id))}
      ${typeof renderProcessNotes === "function"
        ? renderProcessNotes(
            requestData.request_group?.group_id || requestData.request_id,
            {
              request_id: requestData.request_id,
              process_name: requestData.process_name,
              process_note: requestData.process_note,
              process_notes: requestData.process_notes,
            },
            false,
          )
        : (requestData.process_note?.trim()
          ? `<div class="process-note-box"><b>Process Note:</b> ${E(requestData.process_note.trim())}</div>`
          : "")}

      <div class="request-meta">
        <div>Created at: <b>${escapeHtml(formatSubmissionTimestamp(requestData.created_at))}</b></div>
        <div>
          Lot ID:
          <b>${E(requestData.lot_id)}</b>
        </div>

        <div>
          Quantity:
          <b>${E(requestData.quantity)}</b>
        </div>

        <div>
          Due Date:
          <b>${E(requestData.due_date)}</b>
        </div>
        <div>
          Assigned Operator:
          <b>${E(requestData.assigned_operator_name)}</b>
        </div>
        ${(typeof workspaceExtraFieldEntries === "function"
          ? workspaceExtraFieldEntries(requestData)
          : [
              ...(requestData.laserscribe ? [["Laserscribe", String(requestData.laserscribe).trim()]] : []),
              ...Object.entries(requestData.extra_fields || {})
                .filter(([code, val]) => code !== "laserscribe" && String(val || "").trim())
                .map(([code, val]) => [requestData.extra_field_labels?.[code] || code.replace(/_/g, " "), String(val).trim()]),
            ].filter(([, val]) => val)
        ).map(([label, val]) => `<div>${escapeHtml(label)}: <b>${escapeHtml(val)}</b></div>`).join("")}
      </div>

      ${rejectNoteSection}

      ${operatorTransferSection}

      <h3>Requested Data</h3>

      ${dataTable(requestedItems)}

      ${
        requestData.request_group
          ? combinedRequestSection(requestData.request_group)
          : ""
      }

      ${processTemplateArea}
      ${operatorUploadArea || submissionActions}
      <div id="prevComments-${E(requestData.request_id)}">${typeof previousFileCommentsMarkup === "function" ? previousFileCommentsMarkup(requestData.previous_file_comments) : ""}</div>
      ${requestData.operator_note?.trim()
        ? `<section class="panel request-note-panel operator-note-panel"><h3>Operator Note</h3><div class="request-note-content">${E(requestData.operator_note.trim())}</div></section>`
        : ""}
      ${completeWithoutExcelArea}
      ${submissionRequiredNotice}
      ${adminStatusSection}
      ${ownerReviewActions}
      ${requestTimelineSection(requestData.timeline)}
    `;
    checkProcessTemplateAvailability();
    await loadRequestOperators(requestData);
  } catch (error) {
    work.innerHTML = `
      <button
        type="button"
        onclick="goBackFromRequest()"
      >
        Back
      </button>

      <div class="system-message">
        ${E(error.message)}
      </div>
    `;
  }
}

function formatSubmissionTimestamp(value) {
  if (!value) return "-";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? String(value) : date.toLocaleString();
}


function uploadArea(
  requestId,
  controlKey = "",
  isCombined = false,
  hasExistingSubmission = false,
  existingSubmissionId = "",
  submissionActions = ""
) {
  const suffix = controlKey
    ? `-${controlKey.replaceAll(/[^a-zA-Z0-9_-]/g, "-")}`
    : "";
  const fileId = `excelFile${suffix}`;
  const resultId = `uploadResult${suffix}`;
  const canSubmitExisting = Boolean(!isCombined && existingSubmissionId);
  return `
    <h3>Import File</h3>

    <div class="upload-box">
      <input
        id="${fileId}"
        type="file"
        multiple
        accept=".xlsx,.xlsm,.xls,.csv,.txt,.pdf,.png,.jpg,.jpeg,.gif,.webp,.bmp,.doc,.docx,.ppt,.pptx"
      >

      <button
        type="button"
        onclick="
          uploadExcel(
            ${serializeJsAttr(requestId)},
            ${serializeJsAttr(fileId)},
            ${serializeJsAttr(resultId)},
            ${isCombined ? "true" : "false"}
          )
        "
      >
        ${hasExistingSubmission ? "Add / Replace File" : "Upload File(s)"}
      </button>
    </div>
    ${submissionActions}
    <div id="${resultId}"></div>
    ${
      isCombined
        ? ""
        : `<label class="request-note-label" for="${resultId}-operator-note">
             Operator Note (optional)
             <textarea id="${resultId}-operator-note" maxlength="1000" rows="2"
               placeholder="Optional note for the Owner"></textarea>
           </label>
           <div class="actions">
             <button
               id="${resultId}-submit-button"
               class="primary"
               type="button"
               ${canSubmitExisting ? `data-submission-id="${escapeHtml(existingSubmissionId)}"` : "disabled"}
               onclick="submitSingleRequest(${serializeJsAttr(`${resultId}-submit-button`)}, ${serializeJsAttr(`${resultId}-operator-note`)})"
             >
               Submit for Review
             </button>
           </div>`
    }
  `;
}

function processTemplateDownloadArea(
  requestId,
  productCode,
  processCode,
  templateProfile = "",
  selectedTemplates = null,
  submissions = null,
  extraHeaderAction = "",
  extraBodyHtml = ""
) {
  if (Array.isArray(selectedTemplates) && selectedTemplates.length) {
    return `
      <section class="process-template-download panel">
        <div>
          <div class="process-template-header">
            <h3>Process Templates (${selectedTemplates.length})</h3>
            ${extraHeaderAction}
          </div>
          <div class="process-template-multi-list">
            ${selectedTemplates.map(tpl => `
              <div class="process-template-multi-item">
                <span><b>${E(tpl.label || tpl.fileName || tpl.id)}</b>${tpl.fileName && tpl.fileName !== tpl.label ? ` <small class="muted">(${E(tpl.fileName)})</small>` : ""}</span>
                <div class="process-template-download-actions">
                  <button type="button" onclick="openProcessTemplatePreview({productCode: ${J(productCode)}, processCode: ${J(processCode)}, requestId: ${J(requestId)}, templateProfile: ${J(tpl.kind === "fixed" ? tpl.id : "")}, templateId: ${J(tpl.kind === "uploaded" ? tpl.id : "")}, downloadUrl: ${J(tpl.downloadUrl)}})">Preview</button>
                  <button type="button" onclick="return downloadProcessTemplate(${J(tpl.downloadUrl)}, event)">Download</button>
                </div>
              </div>
            `).join("")}
          </div>
          ${extraBodyHtml}
        </div>
      </section>
    `;
  }
  const profileParam = templateProfile
    ? `&templateProfile=${encodeURIComponent(templateProfile)}`
    : "";
  const downloadUrl = `/api/process-templates/${encodeURIComponent(productCode)}/${encodeURIComponent(processCode)}/download?requestId=${encodeURIComponent(requestId)}${profileParam}`;
  const availabilityUrl = `/api/process-templates/${encodeURIComponent(productCode)}/${encodeURIComponent(processCode)}/availability?requestId=${encodeURIComponent(requestId)}${profileParam}`;
  return `
    <section class="process-template-download panel"
      data-template-availability="${E(availabilityUrl)}"
      data-template-download="${E(downloadUrl)}"
      data-template-product="${E(productCode)}"
      data-template-process="${E(processCode)}"
      data-template-request-id="${E(requestId)}"
      data-template-profile="${E(templateProfile)}">
      <div>
        <h3>Process Template</h3>
        <p class="process-template-download-status" role="status" aria-live="polite">
          Checking template availability...
        </p>
      </div>
      <div class="process-template-download-actions">
        <button class="process-template-preview-button" type="button" disabled
          onclick="return openProcessTemplatePreviewFromControl(this)">
          Preview Template
        </button>
        <button class="process-template-download-button" type="button" disabled
          onclick="return downloadProcessTemplate(this.dataset.downloadUrl, event)">
          Download Process Template
        </button>
        ${extraHeaderAction}
      </div>
      ${extraBodyHtml}
    </section>
  `;
}

function openProcessTemplatePreviewFromControl(button) {
  const control = button?.closest?.("[data-template-availability]");
  if (!control || typeof openProcessTemplatePreview !== "function") return false;
  openProcessTemplatePreview({
    productCode: control.dataset.templateProduct || "",
    processCode: control.dataset.templateProcess || "",
    requestId: control.dataset.templateRequestId || "",
    templateProfile: control.dataset.templateProfile || "",
    downloadUrl: control.dataset.templateDownload || "",
  });
  return false;
}

async function checkProcessTemplateAvailability() {
  const controls = document.querySelectorAll("[data-template-availability]");
  await Promise.all([...controls].map(async control => {
    const status = control.querySelector(".process-template-download-status");
    const button = control.querySelector(".process-template-download-button");
    const previewButton = control.querySelector(".process-template-preview-button");
    try {
      const result = await fetchJson(control.dataset.templateAvailability, {
        cache: "no-store",
      });
      if (result.available) {
        status.textContent = result.fileName
          ? `A template is available for this process (${result.fileName}).`
          : "A template is available for this process.";
        button.disabled = false;
        button.dataset.downloadUrl = control.dataset.templateDownload;
        if (previewButton) previewButton.disabled = false;
      } else {
        status.textContent = "No template is uploaded for this process. Ask an Administrator or Owner to upload one.";
        if (previewButton) previewButton.disabled = true;
      }
    } catch (error) {
      status.textContent = `Unable to check template availability: ${error.message}`;
    }
  }));
}
