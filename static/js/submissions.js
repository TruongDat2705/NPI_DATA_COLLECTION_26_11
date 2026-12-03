async function uploadExcel(
  requestId,
  fileId = "excelFile",
  resultId = "uploadResult",
  isCombined = false
) {
  const fileInput =
    document.getElementById(
      fileId
    );

  const file = fileInput?.files[0];

  if (!file) {
    alert("Choose an Excel file.");
    return;
  }

  try {
    const formData =
      new FormData();

    formData.append(
      "file",
      file
    );

    const result = await fetchJson(
      `/api/requests/${encodeURIComponent(requestId)}/upload`,
      {
        method: "POST",
        body: formData,
      }
    );

    currentSubmission =
      result.submissionId;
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
      const submitButton = document.getElementById(
        `${resultId}-submit-button`
      );
      if (submitButton) {
        submitButton.disabled = false;
        submitButton.dataset.submissionId = result.submissionId;
      }
    }

    const actions = document.getElementById(
      submissionActionsId(requestId)
    );
    const resultContainer = document.getElementById(resultId);
    if (actions) {
      actions.innerHTML = submissionActionButtons(result.submissionId);
      resultContainer.innerHTML = '<span class="tag">Replacement file uploaded. Use Preview Excel to inspect or submit when ready.</span>';
    } else {
      resultContainer.innerHTML = `
        <div id="${submissionActionsId(requestId)}" class="actions">
          ${submissionActionButtons(result.submissionId)}
        </div>
        <span class="tag">File uploaded. Use Preview Excel to inspect or submit when ready.</span>
      `;
    }
  } catch (error) {
    alert(error.message);
  }
}

function submissionActionsId(requestId) {
  const safeRequestId = String(requestId).replaceAll(/[^a-zA-Z0-9_-]/g, "-");
  return `submission-actions-${safeRequestId}`;
}

function submissionActionButtons(submissionId) {
  const downloadUrl = `/api/submissions/${encodeURIComponent(submissionId)}/download`;
  return `
    <button type="button" onclick="openPreview(${J(submissionId)})">Preview Excel</button>
    <button type="button" onclick="location.href=${J(downloadUrl)}">Download Original</button>
  `;
}

function submitSingleRequest(buttonId) {
  const button = document.getElementById(buttonId);
  const submissionId = button?.dataset.submissionId;
  if (!submissionId) {
    alert("Upload an Excel file before submitting this Request.");
    return;
  }
  return submitExcel(submissionId);
}


async function submitExcel(
  submissionId
) {
  try {
    await fetchJson(
      `/api/submissions/${encodeURIComponent(submissionId)}/submit`,
      {
        method: "POST",
      }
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


async function review(action) {
  if (action !== "approve" && action !== "reject") return;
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
  const confirmed = typeof window !== "undefined" && typeof window.confirm === "function"
    ? window.confirm(
        action === "approve"
          ? `Approve request ${currentRequest.request_id}?`
          : `Reject request ${currentRequest.request_id}?`
      )
    : true;
  if (!confirmed) return;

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

    alert(
      action === "approve"
        ? "Approved."
        : "Rejected."
    );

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
    const hasImages = preview.images?.length > 0;
    const hasPopulatedData = preview.rows.length > 1
      && preview.rows.slice(1).some(row => row.some(
        value => value !== "" && value !== null && value !== undefined
      ));

    selection = null;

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

      <div class="preview-workbook-actions" role="group" aria-label="Workbook actions">
        <button id="previewAnalysisButton" type="button" aria-expanded="false"
          onclick="togglePreviewAnalysis(${J(submissionId)})">Show Data Analysis</button>
      </div>

      <div class="controls">
        <button onclick="copySelected()">
          Copy Selected Cells
        </button>
        <button onclick="copySheet()">
          Copy Entire Sheet
        </button>

        <button
          type="button"
          id="previewDownloadButton"
        >
          Download Original
        </button>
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
