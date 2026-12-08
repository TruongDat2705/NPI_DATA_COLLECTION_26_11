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
  const templateIdSuffix = dialog._previewState?.templateId
    ? `&templateId=${encodeURIComponent(dialog._previewState.templateId)}`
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
                    const imageUrl = `${safeImageBaseUrl}/${imageIndex}?sheet=${encodeURIComponent(data.sheetName || "")}${requestSuffix}${profileSuffix}${templateIdSuffix}`;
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
    templateId: options.templateId || "",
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
          templateId: state.templateId || undefined,
          items: state.draftItems,
          sheet: state.sheet,
        }),
      });
    } else {
      const pairs = [];
      if (state.requestId) pairs.push(`requestId=${encodeURIComponent(state.requestId)}`);
      if (state.templateProfile) pairs.push(`templateProfile=${encodeURIComponent(state.templateProfile)}`);
      if (state.templateId) pairs.push(`templateId=${encodeURIComponent(state.templateId)}`);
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

function getTemplateInspectionDialog() {
  let dialog = document.getElementById("templateInspectionDialog");
  if (dialog) return dialog;
  dialog = document.createElement("dialog");
  dialog.id = "templateInspectionDialog";
  dialog.className = "template-preview-dialog template-inspection-dialog";
  dialog.innerHTML = `
    <div class="template-preview-header">
      <div>
        <h3 class="template-inspection-title" style="margin:0">Template Structure Inspection</h3>
        <div class="template-inspection-subtitle muted"></div>
      </div>
      <div class="template-preview-header-actions">
        <button type="button" class="template-inspection-save-button primary" disabled>Save Structure</button>
        <button type="button" class="template-inspection-close">Close</button>
      </div>
    </div>
    <div class="template-inspection-body"></div>
  `;
  dialog.querySelector(".template-inspection-close")?.addEventListener("click", () => dialog.close());
  dialog.addEventListener("click", event => {
    if (event.target === dialog) dialog.close();
  });
  document.body.appendChild(dialog);
  return dialog;
}

function renderTemplateInspectionEditor(dialog, metadata) {
  const esc = _escapeTemplateHtml;
  const body = dialog.querySelector(".template-inspection-body");
  if (!body) return;
  const inspection = metadata?.inspection || {summary: {}, sheets: []};
  const summary = inspection.summary || {};
  const sheets = Array.isArray(inspection.sheets) ? inspection.sheets : [];

  body.innerHTML = `
    <div class="inspection-top-bar">
      <label class="inspection-name-field">
        Template Display Name
        <input id="inspectionTemplateName" type="text" maxlength="120" value="${esc(metadata?.templateName || metadata?.fileName || "")}">
      </label>
      <div class="inspection-summary-badges">
        <span class="tag">Metadata: ${Number(summary.metadataCount || 0)}</span>
        <span class="tag">Data Tables: ${Number(summary.dataTableCount || 0)}</span>
        <span class="tag">Formula Tables: ${Number(summary.formulaTableCount || 0)}</span>
        <span class="tag">X: ${Number(summary.xColumnCount || 0)} · Y: ${Number(summary.yColumnCount || 0)}</span>
      </div>
    </div>
    <div class="inspection-sheets">
      ${sheets.map((sheet, sheetIndex) => {
        if (sheet.sheetType === "image_sheet") {
          return `
            <section class="panel inspection-sheet-panel">
              <h4>Sheet: ${esc(sheet.sheetName)} <span class="tag">Image / Photo Sheet</span></h4>
              <p class="muted">Used for embedded QC photos; excluded from X/Y numeric analysis.</p>
            </section>
          `;
        }
        const metaItems = Array.isArray(sheet.metadata) ? sheet.metadata : [];
        const allTables = [
          ...(Array.isArray(sheet.tables) ? sheet.tables : []),
          ...(Array.isArray(sheet.formulaTables) ? sheet.formulaTables : []),
        ];
        return `
          <section class="panel inspection-sheet-panel" data-sheet-index="${sheetIndex}">
            <h4>Sheet: ${esc(sheet.sheetName)}</h4>
            <div class="inspection-subsection">
              <div class="inspection-subsection-head">
                <b>Metadata / Spec Fields (${metaItems.length})</b>
                <button type="button" class="inspection-add-meta" data-sheet-index="${sheetIndex}">+ Add Metadata Field</button>
              </div>
              <div class="inspection-meta-list" data-sheet-index="${sheetIndex}">
                ${metaItems.length ? metaItems.map((m, mIdx) => `
                  <div class="inspection-meta-row" data-sheet-index="${sheetIndex}" data-meta-index="${mIdx}">
                    <input type="text" class="inspection-meta-key" value="${esc(m.key)}" placeholder="Field label" maxlength="120">
                    <input type="text" class="inspection-meta-cell" value="${esc(m.cell)}" placeholder="Label cell (e.g. R35)" maxlength="16">
                    <input type="text" class="inspection-meta-value-cell" value="${esc(m.valueCell)}" placeholder="Value cell (e.g. S35)" maxlength="16">
                    <input type="text" class="inspection-meta-formula-cell" value="${esc(m.formulaCell || "")}" placeholder="Formula cell" maxlength="16">
                    <button type="button" class="danger inspection-remove-meta" onclick="this.closest('.inspection-meta-row')?.remove()">Remove</button>
                  </div>
                `).join("") : '<div class="muted inspection-meta-empty">No metadata fields detected.</div>'}
              </div>
            </div>
            <div class="inspection-subsection">
              <b>Detected Tables (${allTables.length})</b>
              ${allTables.length ? allTables.map((tbl, tIdx) => {
                const cols = Array.isArray(tbl.columns) ? tbl.columns : [];
                return `
                  <div class="inspection-table-card" data-sheet-index="${sheetIndex}" data-table-index="${tIdx}">
                    <div class="inspection-table-head">
                      <div>
                        <b>${esc(tbl.title || tbl.tableId)}</b>
                        <span class="muted">Range ${esc(tbl.range || "-")} · ${Number(tbl.dataRowCount || 0)} data row(s) · ${Number(tbl.formulaCount || 0)} formula cell(s)</span>
                      </div>
                      <label>
                        Table Role
                        <select class="inspection-table-type">
                          <option value="data_table"${tbl.tableType === "data_table" ? " selected" : ""}>Data Table</option>
                          <option value="formula_table"${tbl.tableType === "formula_table" ? " selected" : ""}>Formula Table</option>
                          <option value="ignore"${tbl.tableType === "ignore" ? " selected" : ""}>Ignore</option>
                        </select>
                      </label>
                    </div>
                    ${Array.isArray(tbl.sampleFormulas) && tbl.sampleFormulas.length ? `
                      <div class="muted inspection-sample-formulas">Formulas: ${tbl.sampleFormulas.map(f => `<code>${esc(f)}</code>`).join(" · ")}</div>
                    ` : ""}
                    ${cols.length ? `
                      <div class="wrap"><table class="inspection-columns-table">
                        <thead><tr><th>Col</th><th>Detected Header</th><th>Axis Role</th><th>Formulas</th></tr></thead>
                        <tbody>
                          ${cols.map((col, cIdx) => `
                            <tr class="inspection-col-row" data-col-index="${cIdx}">
                              <td><b>${esc(col.column)}</b></td>
                              <td><input type="text" class="inspection-col-label" value="${esc(col.label)}" maxlength="160"></td>
                              <td>
                                <select class="inspection-col-axis">
                                  <option value="X"${col.axis === "X" ? " selected" : ""}>X (Index / Group)</option>
                                  <option value="Y"${col.axis === "Y" ? " selected" : ""}>Y (Measured)</option>
                                  <option value="FORMULA"${col.axis === "FORMULA" ? " selected" : ""}>Formula</option>
                                  <option value="IGNORE"${col.axis === "IGNORE" ? " selected" : ""}>Ignore</option>
                                </select>
                              </td>
                              <td>${Number(col.formulaCount || 0)}</td>
                            </tr>
                          `).join("")}
                        </tbody>
                      </table></div>
                    ` : ""}
                  </div>
                `;
              }).join("") : '<div class="muted">No tables detected in this sheet.</div>'}
            </div>
          </section>
        `;
      }).join("")}
    </div>
    <div id="inspectionSaveStatus" class="muted" role="status"></div>
  `;

  body.querySelectorAll(".inspection-add-meta").forEach(btn => {
    btn.addEventListener("click", () => {
      const sIdx = btn.dataset.sheetIndex;
      const list = body.querySelector(`.inspection-meta-list[data-sheet-index="${sIdx}"]`);
      if (!list) return;
      list.querySelector(".inspection-meta-empty")?.remove();
      const row = document.createElement("div");
      row.className = "inspection-meta-row";
      row.innerHTML = `
        <input type="text" class="inspection-meta-key" value="" placeholder="Field label" maxlength="120">
        <input type="text" class="inspection-meta-cell" value="" placeholder="Label cell (e.g. R35)" maxlength="16">
        <input type="text" class="inspection-meta-value-cell" value="" placeholder="Value cell (e.g. S35)" maxlength="16">
        <input type="text" class="inspection-meta-formula-cell" value="" placeholder="Formula cell" maxlength="16">
        <button type="button" class="danger inspection-remove-meta">Remove</button>
      `;
      row.querySelector(".inspection-remove-meta")?.addEventListener("click", () => row.remove());
      list.appendChild(row);
    });
  });
}

function collectTemplateInspectionPayload(dialog, baseInspection) {
  const body = dialog.querySelector(".template-inspection-body");
  const templateName = body?.querySelector("#inspectionTemplateName")?.value.trim() || "";
  const baseSheets = Array.isArray(baseInspection?.sheets) ? baseInspection.sheets : [];
  const nextSheets = baseSheets.map((sheet, sheetIndex) => {
    if (sheet.sheetType === "image_sheet") return sheet;
    const panel = body?.querySelector(`.inspection-sheet-panel[data-sheet-index="${sheetIndex}"]`);
    if (!panel) return sheet;
    const metadata = [...panel.querySelectorAll(".inspection-meta-row")].map(row => ({
      key: row.querySelector(".inspection-meta-key")?.value.trim() || "",
      cell: row.querySelector(".inspection-meta-cell")?.value.trim() || "",
      valueCell: row.querySelector(".inspection-meta-value-cell")?.value.trim() || "",
      formulaCell: row.querySelector(".inspection-meta-formula-cell")?.value.trim() || "",
      hasFormula: Boolean(row.querySelector(".inspection-meta-formula-cell")?.value.trim()),
    })).filter(item => item.key);
    const baseTables = [
      ...(Array.isArray(sheet.tables) ? sheet.tables : []),
      ...(Array.isArray(sheet.formulaTables) ? sheet.formulaTables : []),
    ];
    const updatedTables = baseTables.map((tbl, tIdx) => {
      const card = panel.querySelector(`.inspection-table-card[data-table-index="${tIdx}"]`);
      if (!card) return tbl;
      const tableType = card.querySelector(".inspection-table-type")?.value || tbl.tableType;
      const cols = (Array.isArray(tbl.columns) ? tbl.columns : []).map((col, cIdx) => {
        const colRow = card.querySelector(`.inspection-col-row[data-col-index="${cIdx}"]`);
        if (!colRow) return col;
        return {
          ...col,
          label: colRow.querySelector(".inspection-col-label")?.value.trim() || col.label,
          axis: colRow.querySelector(".inspection-col-axis")?.value || col.axis,
        };
      });
      return {...tbl, tableType, columns: cols};
    });
    return {
      ...sheet,
      metadata,
      tables: updatedTables.filter(t => t.tableType !== "formula_table"),
      formulaTables: updatedTables.filter(t => t.tableType === "formula_table"),
    };
  });
  return {
    templateName,
    inspection: {sheets: nextSheets},
  };
}

async function openTemplateInspectionDialog(options = {}) {
  const productCode = String(options.productCode || "").trim();
  const processCode = String(options.processCode || "").trim();
  const templateId = String(options.templateId || "LEGACY").trim() || "LEGACY";
  if (!productCode || !processCode) return;

  const dialog = getTemplateInspectionDialog();
  const title = dialog.querySelector(".template-inspection-title");
  const subtitle = dialog.querySelector(".template-inspection-subtitle");
  const body = dialog.querySelector(".template-inspection-body");
  const saveButton = dialog.querySelector(".template-inspection-save-button");
  if (title) title.textContent = `Template Inspection — ${options.processName || processCode}`;
  if (subtitle) subtitle.textContent = `${productCode} · ${processCode} · ${templateId}`;
  if (saveButton) saveButton.disabled = true;
  if (body) body.innerHTML = '<div class="empty">Inspecting Excel structure...</div>';
  if (!dialog.open) dialog.showModal?.();

  try {
    const url = `/api/admin/process-templates/${encodeURIComponent(productCode)}/${encodeURIComponent(processCode)}/${encodeURIComponent(templateId)}/inspection`;
    const data = await _templateFetchJson(url, {cache: "no-store"});
    const templateMeta = data?.template || {};
    renderTemplateInspectionEditor(dialog, templateMeta);
    if (saveButton) {
      saveButton.disabled = false;
      saveButton.onclick = async () => {
        saveButton.disabled = true;
        const statusEl = dialog.querySelector("#inspectionSaveStatus");
        if (statusEl) statusEl.textContent = "Saving template structure...";
        try {
          const payload = collectTemplateInspectionPayload(dialog, templateMeta.inspection);
          const updated = await _templateFetchJson(url, {
            method: "PUT",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify(payload),
          });
          renderTemplateInspectionEditor(dialog, updated.template);
          const nextStatusEl = dialog.querySelector("#inspectionSaveStatus");
          if (nextStatusEl) nextStatusEl.textContent = "Structure saved.";
          options.onSaved?.(updated.template);
        } catch (err) {
          if (statusEl) statusEl.textContent = err.message;
        } finally {
          saveButton.disabled = false;
        }
      };
    }
  } catch (error) {
    if (body) body.innerHTML = `<div class="system-message">${_escapeTemplateHtml(error.message)}</div>`;
  }
}
