function _safeTemplateUrl(url) {
  const value = String(url ?? "").trim();
  if (
    !value
    || !value.startsWith("/")
    || value.startsWith("//")
    || value.startsWith("/\\")
    || /[\u0000-\u001F\u007F]/.test(value)
  ) {
    return "";
  }
  return value;
}

async function downloadProcessTemplate(url, event) {
  event?.preventDefault();
  event?.stopPropagation();
  const safeUrl = _safeTemplateUrl(url);
  if (!safeUrl) return false;
  window.location.assign(safeUrl);
  return false;
}

function _escapeTemplateHtml(value) {
  if (typeof E === "function") return E(value);
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

async function _templateFetchJson(url, options = {}) {
  if (typeof fetchJson === "function") {
    return fetchJson(url, options);
  }
  const response = typeof csrfFetch === "function"
    ? await csrfFetch(url, options)
    : await fetch(url, {
        credentials: "same-origin",
        ...options,
      });
  if (response.status === 401) {
    window.location?.replace?.("/login");
    throw new Error("Authentication required.");
  }
  let data = {};
  try {
    data = await response.json();
  } catch {}
  if (!response.ok) {
    throw new Error(data.message || `Request failed (${response.status}).`);
  }
  return data;
}

function _renderTemplatePreviewBody(dialog, data) {
  const body = dialog.querySelector(".template-preview-body");
  const title = dialog.querySelector(".template-preview-title");
  const subtitle = dialog.querySelector(".template-preview-subtitle");
  const downloadButton = dialog.querySelector(".template-preview-download-button");
  if (!body) return;

  const esc = _escapeTemplateHtml;
  const label = dialog._previewState?.processName || data.processCode || "Process Template";
  if (title) title.textContent = `Template Preview — ${label}`;
  if (subtitle) {
    const parts = [
      data.productCode,
      data.processCode,
      data.fileName,
      data.isDraft ? "Draft Preview" : (data.requestId ? `Request ${data.requestId}` : "Master Template"),
    ].filter(Boolean);
    subtitle.textContent = parts.join(" · ");
  }
  if (downloadButton) {
    const safeDownloadUrl = _safeTemplateUrl(data.downloadUrl);
    if (safeDownloadUrl) {
      downloadButton.hidden = false;
      downloadButton.onclick = event => downloadProcessTemplate(safeDownloadUrl, event);
    } else {
      downloadButton.hidden = true;
      downloadButton.onclick = null;
    }
  }

  const notices = [];
  if (data.draftNotice) {
    notices.push(`<div class="template-preview-notice">${esc(data.draftNotice)}</div>`);
  }
  if (Array.isArray(data.hiddenColumns) && data.hiddenColumns.length) {
    notices.push(
      `<div class="template-preview-notice">Hidden unselected columns (${data.hiddenColumns.length}): ${data.hiddenColumns.map(col => esc(col)).join(", ")}</div>`
    );
  }

  const requestSuffix = data.requestId
    ? `&requestId=${encodeURIComponent(data.requestId)}`
    : "";
  const profileSuffix = dialog._previewState?.templateProfile
    ? `&templateProfile=${encodeURIComponent(dialog._previewState.templateProfile)}`
    : "";
  const comments = data.headerComments || {};
  const rows = Array.isArray(data.rows) ? data.rows : [];
  const columnLabels = Array.isArray(data.columnLabels) ? data.columnLabels : [];
  const images = Array.isArray(data.images) ? data.images : [];
  const hasDataRows = rows.length > 1
    && rows.slice(1).some(row => row.some(cell => cell !== "" && cell !== null && cell !== undefined));

  body.innerHTML = `
    ${notices.join("")}
    <div class="spreadsheet">
      <table class="sheet-table">
        <thead>
          <tr>
            <th></th>
            ${columnLabels.map(col => `<th>${esc(col)}</th>`).join("")}
          </tr>
        </thead>
        <tbody>
          ${rows.map((row, rowIndex) => {
            const rowNumber = Number(data.startRow || 1) + rowIndex;
            const isHeaderRow = rowNumber === 1;
            return `
              <tr${isHeaderRow ? ' class="template-header-row"' : ""}>
                <th class="row-number">${rowNumber}</th>
                ${row.map((value, colIndex) => {
                  const commentText = isHeaderRow ? comments[colIndex] || comments[String(colIndex)] : "";
                  const cellImages = images.filter(
                    image => image.row === rowNumber && image.column === colIndex + 1
                  );
                  const imageMarkup = cellImages.map(image => {
                    const safeImageBaseUrl = _safeTemplateUrl(data.imageBaseUrl);
                    const imageIndex = Number(image.index);
                    if (!safeImageBaseUrl || !Number.isInteger(imageIndex) || imageIndex < 0) return "";
                    const imageUrl = `${safeImageBaseUrl}/${imageIndex}?sheet=${encodeURIComponent(data.sheetName || "")}${requestSuffix}${profileSuffix}`;
                    return `<img class="workbook-cell-image" src="${esc(imageUrl)}" alt="Template image in row ${rowNumber}" loading="lazy">`;
                  }).join("");
                  return `
                    <td${commentText ? ` title="${esc(commentText)}"` : ""}>
                      ${esc(value)}
                      ${imageMarkup}
                    </td>
                  `;
                }).join("")}
              </tr>
            `;
          }).join("")}
        </tbody>
      </table>
    </div>
    ${!hasDataRows && !images.length ? '<div class="muted template-preview-empty-hint">Row 1 shows the active column layout for this worksheet. Hover over any column header to inspect specification notes.</div>' : ""}
    ${Array.isArray(data.sheets) && data.sheets.length ? `
      <div class="sheet-tabs">
        ${data.sheets.map(sheetName => `
          <button type="button"
            class="template-preview-sheet-tab${sheetName === data.sheetName ? " on" : ""}"
            data-sheet-name="${esc(sheetName)}">
            ${esc(sheetName)}
          </button>
        `).join("")}
      </div>
    ` : ""}
  `;

  body.querySelectorAll(".template-preview-sheet-tab").forEach(button => {
    button.addEventListener("click", () => {
      const state = dialog._previewState;
      if (!state) return;
      openProcessTemplatePreview({...state, sheet: button.dataset.sheetName || ""});
    });
  });
}

function getProcessTemplatePreviewDialog() {
  let dialog = document.getElementById("processTemplatePreviewDialog");
  if (dialog) return dialog;
  dialog = document.createElement("dialog");
  dialog.id = "processTemplatePreviewDialog";
  dialog.className = "template-preview-dialog";
  dialog.innerHTML = `
    <div class="template-preview-header">
      <div>
        <h3 class="template-preview-title" style="margin:0">Template Preview</h3>
        <div class="template-preview-subtitle muted"></div>
      </div>
      <div class="template-preview-header-actions">
        <button type="button" class="template-preview-download-button primary" hidden>Download</button>
        <button type="button" class="template-preview-close">Close</button>
      </div>
    </div>
    <div class="template-preview-body"></div>
  `;
  dialog.querySelector(".template-preview-close")?.addEventListener("click", () => dialog.close());
  dialog.addEventListener("click", event => {
    if (event.target === dialog) dialog.close();
  });
  document.body.appendChild(dialog);
  return dialog;
}

async function openProcessTemplatePreview(options = {}) {
  const productCode = String(options.productCode || "").trim();
  const processCode = String(options.processCode || "").trim();
  if (!productCode || !processCode) return;

  const dialog = getProcessTemplatePreviewDialog();
  const state = {
    productCode,
    processCode,
    processName: options.processName || processCode,
    requestId: options.requestId || "",
    templateProfile: options.templateProfile || "",
    downloadUrl: options.downloadUrl || "",
    draftItems: Array.isArray(options.draftItems) ? options.draftItems : null,
    sheet: options.sheet || "",
  };
  dialog._previewState = state;
  const token = (dialog._previewToken || 0) + 1;
  dialog._previewToken = token;

  const title = dialog.querySelector(".template-preview-title");
  const subtitle = dialog.querySelector(".template-preview-subtitle");
  const body = dialog.querySelector(".template-preview-body");
  const downloadButton = dialog.querySelector(".template-preview-download-button");
  if (title) title.textContent = `Template Preview — ${state.processName}`;
  if (subtitle) subtitle.textContent = `${productCode} · ${processCode}`;
  if (downloadButton) downloadButton.hidden = true;
  if (body) body.innerHTML = '<div class="empty">Loading template preview...</div>';
  if (!dialog.open) dialog.showModal?.();

  try {
    let data;
    if (state.draftItems !== null) {
      data = await _templateFetchJson("/api/process-templates/preview-draft", {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({
          productCode,
          processCode,
          templateProfile: state.templateProfile || undefined,
          items: state.draftItems,
          sheet: state.sheet,
        }),
      });
    } else {
      const pairs = [];
      if (state.requestId) pairs.push(`requestId=${encodeURIComponent(state.requestId)}`);
      if (state.templateProfile) pairs.push(`templateProfile=${encodeURIComponent(state.templateProfile)}`);
      if (state.sheet) pairs.push(`sheet=${encodeURIComponent(state.sheet)}`);
      const query = pairs.join("&");
      const url = `/api/process-templates/${encodeURIComponent(productCode)}/${encodeURIComponent(processCode)}/preview${query ? `?${query}` : ""}`;
      data = await _templateFetchJson(url, {cache: "no-store"});
    }
    if (dialog._previewToken !== token) return;
    _renderTemplatePreviewBody(dialog, data);
  } catch (error) {
    if (dialog._previewToken !== token || !body) return;
    body.innerHTML = `<div class="system-message">${_escapeTemplateHtml(error.message)}</div>`;
  }
}
