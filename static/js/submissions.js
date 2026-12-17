function _applyUploadResult(result, requestId, resultId, isCombined, fileCount = 1) {
  currentSubmission = result.submissionId;
  if (isCombined && currentCombinedGroupId) {
    currentCombinedSubmissionIds[requestId] = result.submissionId;
    updateCombinedSubmitButton();
    const uploadedCounter = document.getElementById("combinedUploadProgressCount");
    if (uploadedCounter && currentCombinedRequestIds.length) {
      const uploadedCount = Object.keys(currentCombinedSubmissionIds).length;
      uploadedCounter.textContent = String(uploadedCount);
    }
  }
  if (!isCombined) {
    const submitButton = document.getElementById(`${resultId}-submit-button`);
    if (submitButton) {
      submitButton.disabled = false;
      submitButton.dataset.submissionId = result.submissionId;
    }
  }

  const resultContainer = document.getElementById(resultId);
  const actions = _ensureSubmissionActionsContainer(requestId, resultContainer);
  const uploadedName = result.fileName || "";
  const activeList = Array.isArray(result.activeSubmissions) && result.activeSubmissions.length
    ? result.activeSubmissions
    : (Array.isArray(result.uploaded) && result.uploaded.length
        ? result.uploaded.map(item => ({
            submission_id: item.submissionId,
            original_name: item.fileName,
            uploaded_by: item.uploadedBy,
            uploaded_at: item.uploaded_at || item.uploadedAt || null,
            version: item.version,
            status: item.status || result.status || "UPLOADED",
            matched_template: item.matchedTemplate || null,
            comments: [],
          }))
        : [{
            submission_id: result.submissionId,
            original_name: uploadedName,
            uploaded_by: result.uploadedBy,
            uploaded_at: result.uploaded_at || result.uploadedAt || null,
            version: result.version,
            status: result.status || "UPLOADED",
            matched_template: result.matchedTemplate || null,
            comments: [],
          }]);
  const uploadedIds = activeList
    .filter(item => String(item.status || "UPLOADED") === "UPLOADED")
    .map(item => item.submission_id || item.submissionId)
    .filter(Boolean);
  if (isCombined && currentCombinedGroupId && typeof updateProcessSubmitButton === "function") {
    updateProcessSubmitButton(requestId, uploadedIds);
  }
  const canEditFiles = result.canRemove !== false;
  const listMarkup = submissionFileListMarkup(
    activeList,
    requestId,
    resultId,
    isCombined,
    canEditFiles,
    {canReplace: result.canReplace ?? canEditFiles, canCommentSubmitted: false},
  );
  if (actions) {
    actions.innerHTML = listMarkup || submissionActionButtons(result.submissionId);
    if (resultContainer) {
      const statusText = result.replacedSubmissionId
        ? `Replaced file with ${uploadedName || result.submissionId}.`
        : `${fileCount} file(s) uploaded. Total active: ${activeList.length}.`;
      resultContainer.innerHTML = `<span class="tag upload-status-tag">${E(statusText)}</span>`;
    }
  } else if (resultContainer) {
    resultContainer.innerHTML = `
      <div id="${submissionActionsId(requestId)}" class="actions">
        ${listMarkup || submissionActionButtons(result.submissionId)}
      </div>
      <span class="tag upload-status-tag">${fileCount} file(s) uploaded.</span>
    `;
  }
  if (Array.isArray(result.previousFileComments)) {
    const prevEl = document.getElementById(`prevComments-${requestId}`);
    if (prevEl) {
      prevEl.innerHTML = previousFileCommentsMarkup(result.previousFileComments);
    }
  }
}

async function uploadExcel(
  requestId,
  fileId = "excelFile",
  resultId = "uploadResult",
  isCombined = false
) {
  const fileInput = document.getElementById(fileId);
  const files = [...(fileInput?.files || [])];
  if (!files.length) {
    alert("Choose a file to upload.");
    return;
  }

  try {
    const formData = new FormData();
    if (files.length === 1) {
      formData.append("file", files[0]);
    } else {
      files.forEach(file => formData.append("files", file));
    }

    const result = await fetchJson(
      `/api/requests/${encodeURIComponent(requestId)}/upload`,
      {method: "POST", body: formData},
    );
    if (!result.fileName) {
      result.fileName = files[files.length - 1]?.name || "";
    }
    _applyUploadResult(result, requestId, resultId, isCombined, files.length);
    if (fileInput) fileInput.value = "";
  } catch (error) {
    alert(error.message);
  }
}

function triggerReplaceSubmission(
  submissionId,
  requestId,
  resultId = "uploadResult",
  isCombined = false,
) {
  const picker = document.createElement("input");
  picker.type = "file";
  picker.accept = ".xlsx,.xlsm,.xls,.csv,.txt,.pdf,.png,.jpg,.jpeg,.gif,.webp,.bmp,.doc,.docx,.ppt,.pptx";
  picker.onchange = async () => {
    const replacement = picker.files?.[0];
    if (!replacement) return;
    try {
      const formData = new FormData();
      formData.append("file", replacement);
      formData.append("replaceSubmissionId", submissionId);
      const result = await fetchJson(
        `/api/requests/${encodeURIComponent(requestId)}/upload`,
        {method: "POST", body: formData},
      );
      if (!result.fileName) result.fileName = replacement.name;
      _applyUploadResult(result, requestId, resultId, isCombined, 1);
    } catch (error) {
      alert(error.message);
    }
  };
  picker.click();
}

function isExcelFileName(fileName = "") {
  const normalized = String(fileName || "").trim();
  return !normalized || /\.(xlsx|xlsm)$/i.test(normalized);
}

function submissionActionsId(requestId) {
  const safeRequestId = String(requestId).replaceAll(/[^a-zA-Z0-9_-]/g, "-");
  return `submission-actions-${safeRequestId}`;
}

function _ensureSubmissionActionsContainer(requestId, resultContainer) {
  const targetId = submissionActionsId(requestId);
  let actions = document.getElementById(targetId);
  if (actions) {
    if (
      resultContainer
      && typeof resultContainer.contains === "function"
      && resultContainer.contains(actions)
    ) {
      if (typeof resultContainer.before === "function") {
        resultContainer.before(actions);
      } else if (actions.parentElement === resultContainer && resultContainer.parentElement?.insertBefore) {
        resultContainer.parentElement.insertBefore(actions, resultContainer);
      }
    }
    return actions;
  }
  if (resultContainer) {
    if (typeof document.createElement === "function" && typeof resultContainer.before === "function") {
      actions = document.createElement("div");
      actions.id = targetId;
      actions.className = "actions";
      resultContainer.before(actions);
      return actions;
    }
    if (typeof resultContainer.insertAdjacentHTML === "function") {
      resultContainer.insertAdjacentHTML("beforebegin", `<div id="${targetId}" class="actions"></div>`);
      return document.getElementById(targetId);
    }
  }
  return null;
}

function submissionActionButtons(submissionId) {
  const downloadUrl = `/api/submissions/${encodeURIComponent(submissionId)}/download`;
  return `
    <button type="button" onclick="openPreview(${J(submissionId)})">Preview</button>
    <button type="button" onclick="location.href=${J(downloadUrl)}">Download</button>
  `;
}

function submissionTemplateBadge(matchedTemplate, fileName = "") {
  if (!matchedTemplate || typeof matchedTemplate !== "object") return "";
  if (matchedTemplate.matched) {
    const label = matchedTemplate.templateName || matchedTemplate.templateId || "Matched";
    const matchClass = matchedTemplate.method === "stamp"
      ? "template-match-exact"
      : "template-match-auto";
    return `<span class="tag template-match-tag ${matchClass}">Template: ${E(label)}</span>`;
  }
  if (fileName && !isExcelFileName(fileName)) return "";
  return '<span class="tag template-match-tag template-match-unmatched">Template: Unmatched</span>';
}

function submissionCommentItemsMarkup(comments) {
  const entries = Array.isArray(comments) ? comments : [];
  return entries.map(comment => {
    const timeText = typeof formatSubmissionTimestamp === "function"
      ? formatSubmissionTimestamp(comment.createdAt)
      : String(comment.createdAt || "");
    return `
      <div class="submission-comment-item">
        <div class="submission-comment-meta">
          <b>${E(comment.author || "Owner")}</b>
          ${timeText ? `<time class="muted" datetime="${E(comment.createdAt || "")}">${E(timeText)}</time>` : ""}
        </div>
        <div class="request-note-content">${E(comment.text || "")}</div>
      </div>
    `;
  }).join("");
}

function previousFileCommentsMarkup(previousFiles) {
  const entries = (Array.isArray(previousFiles) ? previousFiles : [])
    .filter(item => Array.isArray(item?.comments) && item.comments.length > 0);
  if (!entries.length) return "";
  const totalComments = entries.reduce((sum, item) => sum + item.comments.length, 0);
  return `
    <details class="previous-file-comments-panel">
      <summary>Previous File Comments (${totalComments})</summary>
      <div class="previous-file-comments-list">
        ${entries.map(item => {
          const sid = item.submission_id || item.submissionId || "";
          const fname = item.original_name || item.fileName || sid;
          const uploadedAtRaw = item.uploaded_at || item.uploadedAt || "";
          const uploadedAtText = uploadedAtRaw
            ? (typeof formatSubmissionTimestamp === "function"
              ? formatSubmissionTimestamp(uploadedAtRaw)
              : typeof formatActivityDate === "function"
              ? formatActivityDate(uploadedAtRaw)
              : String(uploadedAtRaw))
            : "";
          return `
            <div class="previous-file-comment-group" data-submission-id="${E(sid)}">
              <div class="previous-file-comment-header">
                <div class="submission-file-meta">
                  <b>${E(fname)}</b>
                  ${item.version ? `<span class="tag">v${E(item.version)}</span>` : ""}
                  ${item.uploaded_by && uploadedAtText
                    ? `<span class="muted">Uploaded by ${E(item.uploaded_by)} · ${E(uploadedAtText)}</span>`
                    : item.uploaded_by
                    ? `<span class="muted">Uploaded by ${E(item.uploaded_by)}</span>`
                    : uploadedAtText
                    ? `<span class="muted">${E(uploadedAtText)}</span>`
                    : ""}
                </div>
                ${sid ? `<button type="button" onclick="openPreview(${J(sid)})">Preview</button>` : ""}
              </div>
              <div class="submission-comments">
                ${submissionCommentItemsMarkup(item.comments)}
              </div>
            </div>
          `;
        }).join("")}
      </div>
    </details>
  `;
}

function submissionFileListMarkup(
  submissions,
  requestId,
  resultId = "uploadResult",
  isCombined = false,
  canRemove = false,
  options = {},
) {
  const items = Array.isArray(submissions) ? submissions : [];
  if (!items.length) return "";
  const canCommentSubmitted = Boolean(options?.canCommentSubmitted);
  const allowReplace = options?.canReplace ?? canRemove;
  const hasComments = items.some(item => Array.isArray(item?.comments) && item.comments.length > 0);
  if (
    items.length === 1
    && !canRemove
    && !allowReplace
    && !canCommentSubmitted
    && !hasComments
    && !items[0]?.matched_template
    && !items[0]?.uploaded_by
    && !items[0]?.uploaded_at
    && !items[0]?.uploadedAt
  ) {
    return submissionActionButtons(items[0].submission_id || items[0].submissionId);
  }
  return `
    <div class="submission-file-list">
      ${items.map(item => {
        const sid = item.submission_id || item.submissionId || "";
        const fname = item.original_name || item.fileName || sid;
        const statusCode = String(item.status || "UPLOADED").toUpperCase();
        const editableState = ["UPLOADED", "SUBMITTED"].includes(statusCode);
        const canDrop = canRemove && editableState;
        const canSwap = Boolean(allowReplace) && editableState;
        const canComment = canCommentSubmitted && statusCode === "SUBMITTED";
        const comments = Array.isArray(item.comments) ? item.comments : [];
        const matchBadge = submissionTemplateBadge(item.matched_template, fname);
        const uploadedAtRaw = item.uploaded_at || item.uploadedAt || "";
        const uploadedAtText = uploadedAtRaw
          ? (typeof formatSubmissionTimestamp === "function"
            ? formatSubmissionTimestamp(uploadedAtRaw)
            : typeof formatActivityDate === "function"
            ? formatActivityDate(uploadedAtRaw)
            : String(uploadedAtRaw))
          : "";
        const uploaderMeta = item.uploaded_by && uploadedAtText
          ? `<span class="muted">Uploaded by ${E(item.uploaded_by)} · ${E(uploadedAtText)}</span>`
          : item.uploaded_by
          ? `<span class="muted">Uploaded by ${E(item.uploaded_by)}</span>`
          : uploadedAtText
          ? `<span class="muted">${E(uploadedAtText)}</span>`
          : "";
        return `
          <div class="submission-file-item" data-submission-id="${E(sid)}">
            <div class="submission-file-meta">
              <b>${E(fname)}</b>
              ${item.version ? `<span class="tag">v${E(item.version)}</span>` : ""}
              ${matchBadge}
              ${uploaderMeta}
            </div>
            <div class="submission-file-actions">
              ${submissionActionButtons(sid)}
              ${canSwap ? `
                <button type="button"
                  onclick="triggerReplaceSubmission(${J(sid)}, ${J(requestId)}, ${J(resultId)}, ${isCombined ? "true" : "false"})">
                  Replace
                </button>
              ` : ""}
              ${canDrop ? `
                <button type="button" class="danger"
                  onclick="removePendingSubmission(${J(sid)}, ${J(requestId)}, ${J(resultId)}, ${isCombined ? "true" : "false"}, ${statusCode === "SUBMITTED" ? "true" : "false"})">
                  Delete
                </button>
              ` : ""}
            </div>
            ${comments.length || canComment ? `
              <div class="submission-comments-wrap">
                <div class="submission-comments" data-comments-for="${E(sid)}">
                  ${submissionCommentItemsMarkup(comments)}
                </div>
                ${canComment ? `
                  <details class="submission-comment-editor">
                    <summary>Comment</summary>
                    <form class="request-note-form" onsubmit="event.preventDefault(); submitSubmissionComment(this, ${J(sid)})">
                      <textarea name="comment" aria-label="Comment for ${E(fname)}" maxlength="1000" rows="2"
                        placeholder="Write a comment for this submitted file" required></textarea>
                      <button type="submit" class="primary">Send Comment</button>
                      <span class="muted" role="status"></span>
                    </form>
                  </details>
                ` : ""}
              </div>
            ` : ""}
          </div>
        `;
      }).join("")}
    </div>
  `;
}

async function submitSubmissionComment(form, submissionId) {
  const editor = form.closest("details");
  const wrap = form.closest(".submission-comments-wrap");
  const statusEl = form.querySelector('[role="status"]');
  const button = form.querySelector('button[type="submit"]');
  const input = form.elements.comment;
  const comment = input.value.trim();
  if (button.disabled) return;
  if (!comment) {
    if (statusEl) statusEl.textContent = "Enter a comment before sending.";
    input.focus();
    return;
  }
  button.disabled = true;
  input.readOnly = true;
  if (statusEl) statusEl.textContent = "";
  try {
    const result = await fetchJson(
      `/api/submissions/${encodeURIComponent(submissionId)}/comments`,
      {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({comment}),
      },
    );
    const listEl = wrap?.querySelector(".submission-comments");
    if (listEl && Array.isArray(result.comments)) {
      listEl.innerHTML = submissionCommentItemsMarkup(result.comments);
    }
    input.value = "";
    if (editor) editor.open = false;
    if (statusEl) statusEl.textContent = "Comment sent.";
  } catch (error) {
    if (statusEl) statusEl.textContent = error.message;
  } finally {
    input.readOnly = false;
    button.disabled = false;
  }
}

async function removePendingSubmission(
  submissionId,
  requestId,
  resultId = "uploadResult",
  isCombined = false,
  isSubmitted = false,
) {
  if (isSubmitted && typeof window !== "undefined" && typeof window.confirm === "function") {
    if (!window.confirm("Delete this submitted file?")) return;
  }
  try {
    const result = await fetchJson(
      `/api/submissions/${encodeURIComponent(submissionId)}`,
      {method: "DELETE"},
    );
    const activeList = Array.isArray(result?.activeSubmissions) ? result.activeSubmissions : [];
    const resultContainer = document.getElementById(resultId);
    const actions = _ensureSubmissionActionsContainer(requestId, resultContainer);
    if (actions) {
      actions.innerHTML = activeList.length
        ? submissionFileListMarkup(activeList, requestId, resultId, isCombined, true, {canReplace: true, canCommentSubmitted: false})
        : '<span class="muted">No files uploaded yet.</span>';
    }
    if (isCombined && currentCombinedGroupId) {
      const uploadedIds = activeList
        .filter(item => String(item.status || "UPLOADED") === "UPLOADED")
        .map(item => item.submission_id || item.submissionId)
        .filter(Boolean);
      if (activeList.length) {
        currentCombinedSubmissionIds[requestId] = activeList[0].submission_id;
      } else {
        delete currentCombinedSubmissionIds[requestId];
      }
      updateCombinedSubmitButton?.();
      if (typeof updateProcessSubmitButton === "function") {
        updateProcessSubmitButton(requestId, uploadedIds);
      }
      const uploadedCounter = document.getElementById("combinedUploadProgressCount");
      if (uploadedCounter && currentCombinedRequestIds.length) {
        uploadedCounter.textContent = String(Object.keys(currentCombinedSubmissionIds).length);
      }
    } else if (!isCombined) {
      const submitButton = document.getElementById(`${resultId}-submit-button`);
      if (submitButton) {
        const nextId = activeList[0]?.submission_id || "";
        submitButton.disabled = !nextId;
        if (nextId) submitButton.dataset.submissionId = nextId;
        else delete submitButton.dataset.submissionId;
      }
    }
    if (resultContainer) {
      resultContainer.innerHTML = `<span class="tag upload-status-tag">File removed. ${activeList.length} file(s) active.</span>`;
    }
    if (Array.isArray(result?.previousFileComments)) {
      const prevEl = document.getElementById(`prevComments-${requestId}`);
      if (prevEl) {
        prevEl.innerHTML = previousFileCommentsMarkup(result.previousFileComments);
      }
    }
  } catch (error) {
    alert(error.message);
  }
}

function submitSingleRequest(buttonId, noteId = "") {
  const button = document.getElementById(buttonId);
  const submissionId = button?.dataset.submissionId;
  if (!submissionId) {
    alert("Upload an Excel file before submitting this Request.");
    return;
  }
  const note = noteId ? (document.getElementById(noteId)?.value?.trim() || "") : "";
  return submitExcel(submissionId, note);
}


async function submitExcel(
  submissionId,
  note = ""
) {
  try {
    const cleanNote = String(note || "").trim();
    const requestOptions = cleanNote
      ? {
          method: "POST",
          headers: {"Content-Type": "application/json"},
          body: JSON.stringify({note: cleanNote}),
        }
      : {method: "POST"};
    await fetchJson(
      `/api/submissions/${encodeURIComponent(submissionId)}/submit`,
      requestOptions
    );

    alert("Submitted for review.");

    await listRequestGroups(
      "PENDING_REVIEW",
      findRequestListButton(
        "PENDING_REVIEW"
      )
    );
  } catch (error) {
    alert(error.message);
  }
}


async function review(action, button) {
  if (role !== "owner" || button?.disabled || (action !== "approve" && action !== "reject")) return;
  const latestSubmission = currentRequest?.submissions?.[0];
  if (!latestSubmission) {
    alert("An Excel submission is required before review.");
    return;
  }
  const noteInput = document.getElementById("singleRequestReviewNote");
  let note = noteInput?.value?.trim() || "";
  if (action === "reject" && !note) {
    if (noteInput) {
      alert("A rejection reason is required.");
      noteInput.focus();
      return;
    }
    note = typeof window !== "undefined" && typeof window.prompt === "function"
      ? window.prompt("Enter a reason for rejecting this request:")?.trim() || ""
      : "Request rejected by Owner.";
    if (!note) return;
  }
  if (action === "reject" && !confirmWorkflowAction(`Reject request ${currentRequest.request_id}?`)) return;

  const buttons = button?.parentElement.querySelectorAll("button") || [];
  buttons.forEach(actionButton => { actionButton.disabled = true; });
  try {
    await fetchJson(
      `/api/requests/`
      + `${encodeURIComponent(currentRequest.request_id)}/`
      + action,
      {
        method: "POST",

        headers: {
          "Content-Type":
            "application/json",
        },

        body: JSON.stringify({
          note,
        }),
      }
    );

    if (action === "reject") alert("Rejected.");

    await listRequestGroups(
      "PENDING_REVIEW",
      findRequestListButton(
        "PENDING_REVIEW"
      )
    );
  } catch (error) {
    alert(error.message);
  } finally {
    buttons.forEach(actionButton => { actionButton.disabled = false; });
  }
}


let previewReturnTargetId = "work";

function resetPreviewState() {
  previewReturnHtml = null;
  previewReturnTargetId = "work";
}

function previewContainer() {
  const detail = document.getElementById("requestHistoryDetail");
  if (detail) {
    return {id: "requestHistoryDetail", element: detail};
  }
  return {id: "work", element: document.getElementById("work")};
}

function returnFromPreview() {
  if (previewReturnHtml === null) {
    return;
  }
  const target = document.getElementById(previewReturnTargetId)
    || document.getElementById("work");
  if (target) {
    target.innerHTML = previewReturnHtml;
  }
  previewReturnHtml = null;
  previewReturnTargetId = "work";
}


async function openPreview(
  submissionId,
  sheetName,
  showAnalysis = false
) {
  try {
    const container = previewContainer();
    const work = container.element;
    if (previewReturnHtml === null) {
      previewReturnHtml = work.innerHTML;
      previewReturnTargetId = container.id;
    }
    currentSubmission =
      submissionId;

    const preview = await fetchJson(
      `/api/submissions/${submissionId}/preview`
      + `?sheet=${encodeURIComponent(
        sheetName || ""
      )}`
    );
    const previewType = preview.previewType || "excel";
    selection = null;

    const readOnlyArchive = Boolean(preview.readOnlyArchive);
    if (previewType !== "excel") {
      const inlineUrl = preview.inlineUrl
        || `/api/submissions/${encodeURIComponent(submissionId)}/preview/file`;
      let bodyMarkup = "";
      if (previewType === "image") {
        bodyMarkup = `
          <div class="file-preview-stage">
            <img class="file-preview-image" src="${E(inlineUrl)}" alt="${E(preview.fileName)}">
          </div>
        `;
      } else if (previewType === "pdf") {
        bodyMarkup = `
          <div class="file-preview-stage">
            <iframe class="file-preview-pdf" src="${E(inlineUrl)}" title="${E(preview.fileName)}"></iframe>
          </div>
          <div class="actions">
            <a class="btn-link" href="${E(inlineUrl)}" target="_blank" rel="noopener noreferrer">Open PDF in New Tab</a>
          </div>
        `;
      } else if (previewType === "csv") {
        const rows = Array.isArray(preview.rows) ? preview.rows : [];
        bodyMarkup = rows.length
          ? `
            <div class="spreadsheet">
              <table class="sheet-table">
                <tbody>
                  ${rows.map((row, rowIndex) => `
                    <tr>
                      <th class="row-number">${rowIndex + 1}</th>
                      ${(Array.isArray(row) ? row : []).map(cell => `<td>${E(cell)}</td>`).join("")}
                    </tr>
                  `).join("")}
                </tbody>
              </table>
            </div>
            ${preview.truncated ? '<p class="muted">Preview truncated to the first 200 KB / 200 rows. Download the complete file.</p>' : ""}
          `
          : '<div class="empty">This CSV file is empty.</div>';
      } else if (previewType === "text") {
        bodyMarkup = `
          <pre class="file-preview-text">${E(preview.text || "")}</pre>
          ${preview.truncated ? '<p class="muted">Preview truncated to the first 200 KB / 500 lines. Download the complete file.</p>' : ""}
        `;
      } else {
        bodyMarkup = `
          <div class="empty">${E(preview.message || "Preview is not supported for this file format. Download the original file to view it.")}</div>
        `;
      }

      work.innerHTML = `
        <button type="button" onclick="returnFromPreview()">Back</button>
        <h3>File Preview: ${E(preview.fileName)}</h3>
        <p class="muted">Data analysis is only available for Excel (.xlsx, .xlsm) files.</p>
        ${readOnlyArchive ? "" : `
          <div class="controls">
            <button type="button" id="previewDownloadButton">Download</button>
          </div>
        `}
        ${bodyMarkup}
      `;
      window.previewData = null;
      window.previewAnalysisSubmissionId = null;
      document.getElementById("previewDownloadButton")?.addEventListener(
        "click",
        () => {
          location.href = `/api/submissions/${encodeURIComponent(submissionId)}/download`;
        }
      );
      return;
    }

    const hasImages = preview.images?.length > 0;
    const hasPopulatedData = preview.rows.length > 1
      && preview.rows.slice(1).some(row => row.some(
        value => value !== "" && value !== null && value !== undefined
      ));

    work.innerHTML = `
      <button
        type="button"
        onclick="returnFromPreview()"
      >
        Back
      </button>

      <h3>
        Workbook Preview:
        ${E(preview.fileName)}
      </h3>

      ${readOnlyArchive ? "" : `
        <div class="preview-workbook-actions" role="group" aria-label="Workbook actions">
          <button id="previewAnalysisButton" type="button" aria-expanded="false"
            onclick="togglePreviewAnalysis(${J(submissionId)})">Show Data Analysis</button>
        </div>
      `}

      <div class="controls">
        <button onclick="copySelected()">
          Copy Selected Cells
        </button>
        <button onclick="copySheet()">
          Copy Entire Sheet
        </button>

        ${readOnlyArchive ? "" : `
          <button
            type="button"
            id="previewDownloadButton"
          >
            Download
          </button>
        `}
      </div>

      <div class="spreadsheet">
        <table class="sheet-table">
          <thead>
            <tr>
              <th></th>

              ${preview.columnLabels.map(
                label => `
                  <th>${E(label)}</th>
                `
              ).join("")}
            </tr>
          </thead>

          <tbody>
            ${preview.rows.map(
              (row, rowIndex) => {
                const rowNumber = (Number(preview.startRow) || 1) + rowIndex;
                return `
                <tr>
                  <th class="row-number">
                    ${rowNumber}
                  </th>

                  ${row.map((value, columnIndex) => {
                    const cellImages = (preview.images || []).filter(
                      image => image.row === rowNumber
                        && image.column === columnIndex + 1
                    );
                    const imageMarkup = cellImages.map(image => {
                      const imageIndex = Number(image.index);
                      if (!Number.isInteger(imageIndex) || imageIndex < 0) return "";
                      const imageUrl = `/api/submissions/${encodeURIComponent(submissionId)}`
                        + `/preview/images/${imageIndex}?sheet=${encodeURIComponent(preview.sheetName)}`;
                      return `<img class="workbook-cell-image" src="${E(imageUrl)}" alt="Image in row ${rowNumber}" loading="lazy">`;
                    }).join("");
                    return `
                      <td
                        data-r="${rowIndex}"
                        data-c="${columnIndex}"
                        onmousedown="
                          cellDown(
                            event,
                            this
                          )
                        "
                        onmouseover="
                          cellOver(
                            event,
                            this
                          )
                        "
                      >
                        ${E(value)}
                        ${imageMarkup}
                      </td>
                    `;
                  }).join("")}
                </tr>
              `;
              }
            ).join("")}
          </tbody>
        </table>
      </div>

      ${
        !hasPopulatedData && !hasImages
          ? '<div class="empty">No populated data rows are present in this worksheet; only the header row is available.</div>'
          : ""
      }

      <div class="sheet-tabs">
        ${preview.sheets.map(
          (sheet, index) => `
            <button
              type="button"
              data-preview-sheet-index="${index}"
              class="${
                sheet === preview.sheetName
                  ? "on"
                  : ""
              }"
            >
              ${E(sheet)}
            </button>
          `
        ).join("")}
      </div>

      <section id="previewAnalysisPanel" class="preview-analysis-panel hide" aria-label="Workbook data analysis">
        <div id="previewAnalysisContent"></div>
      </section>
    `;

    window.previewData = preview;
    window.previewAnalysisSubmissionId = null;
    document.getElementById("previewDownloadButton").addEventListener(
      "click",
      () => {
        location.href = `/api/submissions/${encodeURIComponent(submissionId)}/download`;
      }
    );
    work.querySelectorAll("[data-preview-sheet-index]").forEach(button => {
      button.addEventListener("click", () => {
        const index = Number(button.dataset.previewSheetIndex);
        openPreview(submissionId, preview.sheets[index]);
      });
    });

    document.onmouseup = () => {
      window.dragging = false;
    };
    if (showAnalysis) {
      await togglePreviewAnalysis(submissionId);
    }
  } catch (error) {
    const target = document.getElementById(previewReturnTargetId)
      || document.getElementById("work");
    if (target) {
      target.innerHTML = `
      <button
        type="button"
        onclick="returnFromPreview()"
      >
        Back
      </button>

      <div class="system-message">
        ${E(error.message)}
      </div>
    `;
    }
  }
}

async function togglePreviewAnalysis(submissionId) {
  const panel = document.getElementById("previewAnalysisPanel");
  const button = document.getElementById("previewAnalysisButton");
  if (!panel || !button) return;
  const isOpen = !panel.classList.contains("hide");
  if (isOpen) {
    panel.classList.add("hide");
    button.setAttribute("aria-expanded", "false");
    button.textContent = "Show Data Analysis";
    return;
  }
  panel.classList.remove("hide");
  button.setAttribute("aria-expanded", "true");
  button.textContent = "Hide Data Analysis";
  const content = document.getElementById("previewAnalysisContent");
  if (window.previewAnalysisSubmissionId === submissionId && content?.innerHTML) return;
  window.previewAnalysisSubmissionId = submissionId;
  if (content) content.innerHTML = '<div class="empty">Loading data analysis...</div>';
  await loadPreviewAnalysis(submissionId);
}

async function retryPreviewAnalysis(submissionId) {
  const content = document.getElementById("previewAnalysisContent");
  if (content) content.innerHTML = '<div class="empty">Loading data analysis...</div>';
  window.previewAnalysisSubmissionId = submissionId;
  await loadPreviewAnalysis(submissionId);
}


function cellDown(
  event,
  tableCell
) {
  window.dragging = true;

  selection = {
    r1: Number(tableCell.dataset.r),
    c1: Number(tableCell.dataset.c),
    r2: Number(tableCell.dataset.r),
    c2: Number(tableCell.dataset.c),
  };

  paintSelection();

  event.preventDefault();
}

function cellOver(
  event,
  tableCell
) {
  if (!window.dragging) {
    return;
  }

  selection.r2 =
    Number(tableCell.dataset.r);

  selection.c2 =
    Number(tableCell.dataset.c);

  paintSelection();
}


function paintSelection() {
  if (!selection) {
    return;
  }

  const minimumRow = Math.min(
    selection.r1,
    selection.r2
  );

  const maximumRow = Math.max(
    selection.r1,
    selection.r2
  );

  const minimumColumn = Math.min(
    selection.c1,
    selection.c2
  );

  const maximumColumn = Math.max(
    selection.c1,
    selection.c2
  );

  document
    .querySelectorAll(
      ".sheet-table td"
    )
    .forEach(tableCell => {
      const row = Number(
        tableCell.dataset.r
      );

      const column = Number(
        tableCell.dataset.c
      );

      tableCell.classList.toggle(
        "selected",
        row >= minimumRow
        && row <= maximumRow
        && column >= minimumColumn
        && column <= maximumColumn
      );
    });
}


function selectedText(
  entireSheet = false
) {
  const preview =
    window.previewData;

  if (!preview) {
    return "";
  }

  let startRow = 0;
  let endRow =
    preview.rows.length - 1;

  let startColumn = 0;
  let endColumn =
    preview.columnLabels.length - 1;

  if (
    !entireSheet
    && selection
  ) {
    startRow = Math.min(
      selection.r1,
      selection.r2
    );

    endRow = Math.max(
      selection.r1,
      selection.r2
    );

    startColumn = Math.min(
      selection.c1,
      selection.c2
    );

    endColumn = Math.max(
      selection.c1,
      selection.c2
    );
  }

  return preview.rows
    .slice(
      startRow,
      endRow + 1
    )
    .map(row => (
      row
        .slice(
          startColumn,
          endColumn + 1
        )
        .map(value => String(value ?? ""))
        .join("\t")
    ))
    .join("\n");
}


async function copySelected() {
  await navigator.clipboard.writeText(
    selectedText(false)
  );

  alert("Selected cells copied.");
}


async function copySheet() {
  await navigator.clipboard.writeText(
    selectedText(true)
  );

  alert("Entire sheet copied.");
}


document.addEventListener(
  "copy",
  event => {
    if (
      selection
      && document.querySelector(
        ".spreadsheet"
      )
    ) {
      event.clipboardData.setData(
        "text/plain",
        selectedText(false)
      );

      event.preventDefault();
    }
  }
);


document.addEventListener(
  "DOMContentLoaded",
  loadCurrentUser
);
