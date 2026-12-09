async function getRequirement(query) {
  return fetchJson(
    "/api/requirement?q="
    + encodeURIComponent(query)
  );
}

let requirementSuggestionRequest = 0;
let requirementSuggestionTimer = null;

async function loadRequirementSuggestions(value) {
  const query = value.trim();
  const suggestions = document.getElementById(
    "requirementSuggestions"
  );
  clearTimeout(requirementSuggestionTimer);
  if (!query) {
    suggestions.innerHTML = "";
    suggestions.classList.add("hide");
    return;
  }

  requirementSuggestionTimer = setTimeout(async () => {
    const requestId = ++requirementSuggestionRequest;
    try {
      const result = await fetchJson(
        "/api/requirement/products?q="
        + encodeURIComponent(query),
        {cache: "no-store"}
      );
      if (requestId !== requirementSuggestionRequest) {
        return;
      }
      const products = result.products || [];
      suggestions.innerHTML = "";
      if (!products.length) {
        suggestions.classList.add("hide");
        return;
      }
      products.forEach(product => {
        const button = document.createElement("button");
        button.type = "button";
        button.className = "requirement-suggestion";
        button.textContent = product.productName
          ? `${product.productCode} - ${product.productName}`
          : product.productCode;
        button.addEventListener("mousedown", event => {
          event.preventDefault();
          document.getElementById("rq").value =
            product.productCode;
          suggestions.classList.add("hide");
          reqSearch();
        });
        suggestions.appendChild(button);
      });
      suggestions.classList.remove("hide");
    } catch (error) {
      console.error("Unable to load Data Requirement suggestions.", error);
      suggestions.classList.add("hide");
    }
  }, 150);
}


async function reqSearch() {
  const query = document
    .getElementById("rq")
    .value
    .trim();
  document
    .getElementById("requirementSuggestions")
    .classList.add("hide");

  const output = document.getElementById(
    "ro"
  );

  if (!query) {
    output.innerHTML = '<div class="system-message">Enter a Product Code or Name.</div>';
    return;
  }

  try {
    const data = await getRequirement(
      query
    );

    if (data.status === "NOT_FOUND") {
      output.innerHTML = `
        <p>${E(data.message)}</p>
      `;

      return;
    }

    if (data.entityType === "PACKAGE") {
      output.innerHTML = `
        <h3>Products</h3>

        <div class="controls">
          ${data.products.map(
            product => `
              <button
                onclick="rq.value=${J(product.ProductCode)}; reqSearch();"
              >
                ${
                  E(product.ProductName)
                  || E(product.ProductCode)
                }
              </button>
            `
          ).join("")}
        </div>
      `;

      return;
    }

    output.innerHTML = (
      productHeader(data)
      + processRequirement(
        data.processes,
        data.product.ProductCode
      )
    );
    initializeProcessDocumentActions(output);
  } catch (error) {
    output.innerHTML = `
      <div class="system-message">
        ${E(error.message)}
      </div>
    `;
  }
}


function productHeader(data) {
  return `
    <div class="cards product-summary">
      <div class="card">
        Package

        <b>
          ${E(data.package.PackageCode)}
        </b>
      </div>

      <div class="card">
        Product

        <b>
          ${
            E(data.product.ProductName)
            || E(data.product.ProductCode)
          }
        </b>

        <span class="secondary">
          ${E(data.product.ProductCode)}
        </span>
      </div>

      <div class="card">
        Processes

        <b>
          ${data.processes.length}
        </b>
      </div>
    </div>

  `;
}


function dataTable(
  items,
  checks = false
) {
  if (!Array.isArray(items) || !items.length) {
    return '<div class="empty">No data requirements for this process.</div>';
  }
  return `
    <div class="wrap">
      <table>
        <thead>
          <tr>
            ${
              checks
                ? "<th>Select</th>"
                : ""
            }

            <th>Data</th>
            <th>Type</th>
            <th>Sample Level</th>
            <th>Sample Size</th>
            <th>LSL</th>
            <th>Target</th>
            <th>USL</th>
            <th>Expected</th>
            <th>Measurement Unit</th>
          </tr>
        </thead>

        <tbody>
          ${items.map(
            (item, index) => `
              <tr>
                ${
                  checks
                    ? `
                      <td>
                        <input
                          type="checkbox"
                          class="item-check"
                          data-index="${index}"
                        >
                      </td>
                    `
                    : ""
                }

                <td>
                  <span class="data-name">
                    ${
                      E(item.DataName)
                      || E(item.DataCode)
                    }
                  </span>

                  <span class="data-code">
                    ${E(item.DataCode)}
                  </span>
                </td>

                <td>${E(item.DataType)}</td>
                <td>${E(item.SampleLevel)}</td>
                <td>${E(item.SampleSize)}</td>
                <td>${E(item.LSL)}</td>
                <td>${E(item.Target)}</td>
                <td>${E(item.USL)}</td>

                <td>
                  ${E(item.ExpectedValue)}
                </td>

                <td>
                  ${E(item.StandardUnit)}
                </td>
              </tr>
            `
          ).join("")}
        </tbody>
      </table>
    </div>
  `;
}


function processTemplateDownload(productCode, processCode) {
  const downloadUrl = `/api/process-templates/${encodeURIComponent(productCode)}/${encodeURIComponent(processCode)}/download`;
  return `
    <div class="process-template-action"
      data-template-product="${E(productCode)}"
      data-template-process="${E(processCode)}">
      <span class="process-template-action-status muted"></span>
      <button
        type="button"
        class="primary process-template-download-trigger"
        data-download-url="${E(downloadUrl)}"
        disabled
        title="No template uploaded for this process"
        onclick="return downloadProcessTemplate(this.dataset.downloadUrl, event)"
      >
        Download Excel Template
      </button>
    </div>
  `;
}

function processTemplateUploadBlock(productCode, processCode, processName = "") {
  return `
    <div class="process-template-upload"
      data-product-code="${escapeHtml(productCode)}"
      data-process-code="${escapeHtml(processCode)}"
      data-process-name="${escapeHtml(processName || processCode)}">
      <div class="process-template-upload-header">
        <div>
          <h4>Process Templates</h4>
          <span class="process-template-current-status muted" role="status">Checking templates...</span>
        </div>
        <div class="process-template-manage-actions" hidden>
          <button class="process-template-preview-button" type="button" disabled>Preview Template</button>
          <button class="process-template-download-button" type="button" disabled>Download Template</button>
          <button class="process-template-delete-button danger" type="button" disabled>Delete Template</button>
        </div>
      </div>
      <div class="process-template-entries" aria-live="polite"></div>
      <div class="process-template-upload-controls">
        <label>
          Template Name (optional)
          <input class="process-template-name" type="text" maxlength="120" placeholder="e.g. Chipping Standard">
        </label>
        <label>
          Excel Template (.xlsx, .xlsm) — multiple allowed
          <input class="process-template-file" type="file"
            accept=".xlsx,.xlsm" multiple
            aria-label="Choose Process Template for ${escapeHtml(processCode)}">
        </label>
        <button class="process-template-upload-button" type="button">
          Upload Process Template(s)
        </button>
        <span class="process-template-upload-status" role="status"></span>
      </div>
    </div>
  `;
}

function processDocumentActions(productCode, processCode, processName = "") {
  const attributes = `
    data-process-document
    data-product-code="${escapeHtml(productCode)}"
    data-process-code="${escapeHtml(processCode)}"
    data-process-name="${escapeHtml(processName || processCode)}"
  `;
  const userRole = currentUser?.role;
  const templateBlock = userRole === "OWNER" || userRole === "ADMIN"
    ? processTemplateUploadBlock(productCode, processCode, processName)
    : "";
  if (userRole === "OWNER" || userRole === "OPERATOR") {
    return `
      <div class="process-document-actions" ${attributes}>
        <button class="process-document-open" type="button">
          Process Documents <span class="process-document-count" hidden>0</span>
        </button>
        <span class="process-document-status" role="status">${userRole === "OWNER" ? "Loading documents..." : "Checking documents..."}</span>
      </div>
      ${templateBlock}
    `;
  }
  return templateBlock;
}

function formatProcessDocumentSize(bytes) {
  const value = Number(bytes || 0);
  if (value < 1024) return `${value} B`;
  if (value < 1024 ** 2) return `${(value / 1024).toFixed(1)} KB`;
  if (value < 1024 ** 3) return `${(value / 1024 ** 2).toFixed(1)} MB`;
  return `${(value / 1024 ** 3).toFixed(1)} GB`;
}

function formatProcessDocumentTime(value) {
  if (!value) return "";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? String(value) : date.toLocaleString();
}

function updateProcessDocumentSummary(actions, documents) {
  const count = Array.isArray(documents) ? documents.length : 0;
  const openButton = actions.querySelector(".process-document-open");
  const badge = actions.querySelector(".process-document-count");
  const status = actions.querySelector(".process-document-status");
  if (badge) {
    badge.textContent = String(count);
    badge.hidden = count === 0;
  }
  openButton?.classList?.toggle("primary", count > 0);
  if (status) {
    status.textContent = count
      ? `${count} document(s) attached`
      : "No documents uploaded yet.";
  }
}

function setProcessDocumentsFeedback(dialog, message = "", type = "") {
  const feedback = dialog.querySelector(".process-documents-feedback");
  if (!feedback) return;
  feedback.textContent = message;
  feedback.className = type
    ? `process-documents-feedback ${type}`
    : "process-documents-feedback";
}

function safeProcessDocumentUrl(url) {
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

function renderProcessDocumentsDialogList(dialog, documents) {
  const heading = dialog.querySelector(".process-documents-list-heading");
  const list = dialog.querySelector(".process-documents-list");
  if (!list) return;
  const items = Array.isArray(documents) ? documents : [];
  if (heading) heading.textContent = `Attached Documents (${items.length})`;
  if (!items.length) {
    list.innerHTML = '<div class="empty">No documents uploaded for this process yet.</div>';
    return;
  }
  const canDelete = currentUser?.role === "OWNER";
  list.innerHTML = items.map(doc => {
    const fileName = String(doc.fileName || "");
    const safeDownloadUrl = safeProcessDocumentUrl(doc.downloadUrl);
    const ext = fileName.includes(".")
      ? fileName.split(".").pop().slice(0, 6).toUpperCase()
      : "FILE";
    const meta = [
      formatProcessDocumentSize(doc.fileSize),
      doc.uploadedBy || "",
      formatProcessDocumentTime(doc.uploadedAtUtc),
    ].filter(Boolean).join(" · ");
    return `
      <div class="process-document-item">
        <div class="process-document-item-main">
          <span class="process-document-ext">${escapeHtml(ext)}</span>
          <div>
            <b class="process-document-name">${escapeHtml(fileName)}</b>
            ${meta ? `<span class="process-document-meta muted">${escapeHtml(meta)}</span>` : ""}
          </div>
        </div>
        <div class="process-document-item-actions">
          ${safeDownloadUrl
            ? `<a class="process-document-item-download"
                href="${escapeHtml(safeDownloadUrl)}"
                download="${escapeHtml(fileName)}">Download</a>`
            : `<button type="button" class="process-document-item-download" disabled>Unavailable</button>`}
          ${canDelete ? `<button type="button" class="process-document-item-delete danger"
            data-document-id="${escapeHtml(doc.documentId)}"
            data-file-name="${escapeHtml(fileName)}">Delete</button>` : ""}
        </div>
      </div>
    `;
  }).join("");
}

function getProcessDocumentsDialog() {
  let dialog = document.getElementById("processDocumentsDialog");
  if (dialog) return dialog;
  dialog = document.createElement("dialog");
  dialog.id = "processDocumentsDialog";
  dialog.className = "process-documents-dialog";
  dialog.innerHTML = `
    <div class="process-documents-header">
      <div>
        <h3 class="process-documents-title" style="margin:0">Process Documents</h3>
        <div class="process-documents-subtitle muted"></div>
      </div>
      <button type="button" class="process-documents-close">Close</button>
    </div>
    <section class="process-documents-upload" hidden>
      <div class="upload-box process-documents-upload-box">
        <input type="file" class="process-documents-file" multiple
          aria-label="Choose process document files">
        <button type="button" class="primary process-documents-upload-button">
          Upload Document(s)
        </button>
      </div>
      <p class="muted process-documents-hint">
        Select one or more files, or upload sequentially. Each file is added to this process list.
      </p>
    </section>
    <div class="process-documents-feedback" role="status" aria-live="polite"></div>
    <div class="process-documents-list-heading">Attached Documents (0)</div>
    <div class="process-documents-list"></div>
  `;
  dialog.querySelector(".process-documents-close")?.addEventListener("click", () => dialog.close());
  dialog.addEventListener("click", event => {
    if (event.target === dialog) dialog.close();
  });

  const fileInput = dialog.querySelector(".process-documents-file");
  const uploadButton = dialog.querySelector(".process-documents-upload-button");
  uploadButton?.addEventListener("click", async () => {
    const state = dialog._state;
    const files = [...(fileInput?.files || [])];
    if (!state || !files.length) {
      setProcessDocumentsFeedback(dialog, "Choose one or more files to upload.", "error");
      return;
    }
    uploadButton.disabled = true;
    let uploadedCount = 0;
    try {
      for (let index = 0; index < files.length; index += 1) {
        const file = files[index];
        setProcessDocumentsFeedback(
          dialog,
          `Uploading ${index + 1}/${files.length}: ${file.name}...`,
        );
        const form = new FormData();
        form.append("file", file);
        const result = await fetchJson(
          `/api/process-documents/${encodeURIComponent(state.productCode)}/${encodeURIComponent(state.processCode)}`,
          {method: "POST", body: form},
        );
        uploadedCount += 1;
        state.documents = result.documents || state.documents || [];
        renderProcessDocumentsDialogList(dialog, state.documents);
        state.onChange?.(state.documents);
      }
      if (fileInput) fileInput.value = "";
      setProcessDocumentsFeedback(
        dialog,
        uploadedCount === 1
          ? "Process Document uploaded successfully."
          : `${uploadedCount} Process Documents uploaded successfully.`,
        "success",
      );
    } catch (error) {
      setProcessDocumentsFeedback(
        dialog,
        uploadedCount > 0
          ? `Uploaded ${uploadedCount}/${files.length} file(s). Failed: ${error.message}`
          : error.message,
        "error",
      );
    } finally {
      uploadButton.disabled = false;
    }
  });

  dialog.querySelector(".process-documents-list")?.addEventListener("click", async event => {
    const button = event.target?.closest?.(".process-document-item-delete");
    const state = dialog._state;
    if (!button || !state || currentUser?.role !== "OWNER") return;
    const documentId = button.dataset.documentId;
    const fileName = button.dataset.fileName || "this document";
    const confirmed = typeof confirm === "function"
      ? confirm(`Delete "${fileName}" from this process?`)
      : window.confirm(`Delete "${fileName}" from this process?`);
    if (!documentId || !confirmed) return;
    button.disabled = true;
    setProcessDocumentsFeedback(dialog, `Deleting ${fileName}...`);
    try {
      const result = await fetchJson(
        `/api/process-documents/${encodeURIComponent(state.productCode)}/${encodeURIComponent(state.processCode)}/${encodeURIComponent(documentId)}`,
        {method: "DELETE"},
      );
      state.documents = result.documents || [];
      renderProcessDocumentsDialogList(dialog, state.documents);
      state.onChange?.(state.documents);
      setProcessDocumentsFeedback(dialog, `Deleted ${fileName}.`, "success");
    } catch (error) {
      button.disabled = false;
      setProcessDocumentsFeedback(dialog, error.message, "error");
    }
  });

  document.body.appendChild(dialog);
  return dialog;
}

async function openProcessDocumentsDialog({productCode, processCode, processName, documents, onChange}) {
  const dialog = getProcessDocumentsDialog();
  const state = {
    productCode,
    processCode,
    processName: processName || processCode,
    documents: Array.isArray(documents) ? [...documents] : [],
    onChange,
  };
  dialog._state = state;
  const token = (dialog._loadToken || 0) + 1;
  dialog._loadToken = token;

  const title = dialog.querySelector(".process-documents-title");
  const subtitle = dialog.querySelector(".process-documents-subtitle");
  const uploadSection = dialog.querySelector(".process-documents-upload");
  const fileInput = dialog.querySelector(".process-documents-file");
  if (title) title.textContent = `Process Documents — ${state.processName}`;
  if (subtitle) subtitle.textContent = `${productCode} · ${processCode}`;
  if (uploadSection) uploadSection.hidden = currentUser?.role !== "OWNER";
  if (fileInput) fileInput.value = "";
  setProcessDocumentsFeedback(dialog, "");
  renderProcessDocumentsDialogList(dialog, state.documents);
  dialog.showModal();

  try {
    const result = await fetchJson(
      `/api/process-documents/${encodeURIComponent(productCode)}/${encodeURIComponent(processCode)}`,
      {cache: "no-store"},
    );
    if (dialog._loadToken !== token) return;
    state.documents = result.documents || [];
    renderProcessDocumentsDialogList(dialog, state.documents);
    onChange?.(state.documents);
  } catch (error) {
    if (dialog._loadToken === token) {
      setProcessDocumentsFeedback(dialog, error.message, "error");
    }
  }
}


function initializeProcessDocumentActions(container) {
  container.querySelectorAll("[data-process-document]").forEach(actions => {
    const productCode = actions.dataset.productCode;
    const processCode = actions.dataset.processCode;
    const processName = actions.dataset.processName || processCode;
    const status = actions.querySelector(".process-document-status");
    const openButton = actions.querySelector(".process-document-open");
    let documents = [];
    const syncDocuments = nextDocuments => {
      documents = Array.isArray(nextDocuments) ? nextDocuments : [];
      updateProcessDocumentSummary(actions, documents);
    };

    fetchJson(
      `/api/process-documents/${encodeURIComponent(productCode)}/${encodeURIComponent(processCode)}`,
      {cache: "no-store"}
    ).then(result => {
      syncDocuments(result.documents || []);
    }).catch(error => {
      if (status) status.textContent = error.message;
      console.error("Unable to load Process Document status.", error);
    });

    openButton?.addEventListener("click", () => {
      openProcessDocumentsDialog({
        productCode,
        processCode,
        processName,
        documents,
        onChange: syncDocuments,
      });
    });
  });
  container.querySelectorAll(".process-template-upload")?.forEach(upload => {
    const productCode = upload.dataset.productCode;
    const processCode = upload.dataset.processCode;
    const processName = upload.dataset.processName || processCode;
    const encodedProduct = encodeURIComponent(productCode);
    const encodedProcess = encodeURIComponent(processCode);
    const downloadUrl = `/api/process-templates/${encodedProduct}/${encodedProcess}/download`;
    const fileInput = upload.querySelector(".process-template-file");
    const nameInput = upload.querySelector(".process-template-name");
    const button = upload.querySelector(".process-template-upload-button");
    const status = upload.querySelector(".process-template-upload-status");
    const currentStatus = upload.querySelector(".process-template-current-status");
    const entriesContainer = upload.querySelector(".process-template-entries");
    const manageActions = upload.querySelector(".process-template-manage-actions");
    const previewButton = upload.querySelector(".process-template-preview-button");
    const downloadButton = upload.querySelector(".process-template-download-button");
    const deleteButton = upload.querySelector(".process-template-delete-button");

    const syncTemplateStatus = async () => {
      try {
        const result = await fetchJson(
          `/api/process-templates/${encodedProduct}/${encodedProcess}/availability`,
          {cache: "no-store"},
        );
        const available = Boolean(result?.available);
        const templates = Array.isArray(result?.templates) ? result.templates : [];
        if (manageActions) manageActions.hidden = !(available && !templates.length);
        if (previewButton) previewButton.disabled = !available;
        if (downloadButton) downloadButton.disabled = !available;
        if (deleteButton) deleteButton.disabled = !available;
        if (currentStatus) {
          currentStatus.textContent = templates.length
            ? `${templates.length} template(s) uploaded.`
            : available
              ? [
                  result.fileName || "Template uploaded",
                  result.uploadedBy ? `Uploaded by ${result.uploadedBy}` : "",
                ].filter(Boolean).join(" · ")
              : "No template uploaded yet.";
        }
        if (entriesContainer) {
          entriesContainer.innerHTML = templates.length
            ? templates.map(tpl => {
                const tid = String(tpl.templateId || "LEGACY");
                const sum = tpl.inspectionSummary || {};
                const summaryBadge = tpl.inspectionSummary
                  ? `<span class="tag">Meta ${Number(sum.metadataCount || 0)} · Data ${Number(sum.dataTableCount || 0)} · Formula ${Number(sum.formulaTableCount || 0)} · X:${Number(sum.xColumnCount || 0)} Y:${Number(sum.yColumnCount || 0)}</span>`
                  : "";
                return `
                  <div class="process-template-entry" data-template-id="${escapeHtml(tid)}">
                    <div>
                      <b>${escapeHtml(tpl.templateName || tpl.fileName)}</b>
                      <span class="muted">(${escapeHtml(tpl.fileName)}) · ${escapeHtml(tpl.uploadedBy || "")}</span>
                      ${summaryBadge}
                    </div>
                    <div class="process-template-entry-actions">
                      <button type="button" class="entry-inspect-btn" data-template-id="${escapeHtml(tid)}">Inspect / Edit</button>
                      <button type="button" class="entry-preview-btn" data-template-id="${escapeHtml(tid)}">Preview</button>
                      <button type="button" class="entry-download-btn" data-download-url="${escapeHtml(tpl.downloadUrl || downloadUrl)}">Download</button>
                      <button type="button" class="danger entry-delete-btn" data-template-id="${escapeHtml(tid)}">Delete</button>
                    </div>
                  </div>
                `;
              }).join("")
            : "";
          entriesContainer.querySelectorAll(".entry-inspect-btn").forEach(btn => {
            btn.addEventListener("click", () => {
              if (typeof openTemplateInspectionDialog === "function") {
                openTemplateInspectionDialog({
                  productCode,
                  processCode,
                  processName,
                  templateId: btn.dataset.templateId,
                  onSaved: () => syncTemplateStatus(),
                });
              }
            });
          });
          entriesContainer.querySelectorAll(".entry-preview-btn").forEach(btn => {
            btn.addEventListener("click", () => {
              if (typeof openProcessTemplatePreview === "function") {
                openProcessTemplatePreview({
                  productCode,
                  processCode,
                  processName,
                  templateId: btn.dataset.templateId,
                });
              }
            });
          });
          entriesContainer.querySelectorAll(".entry-download-btn").forEach(btn => {
            btn.addEventListener("click", event => {
              if (typeof downloadProcessTemplate === "function") {
                downloadProcessTemplate(btn.dataset.downloadUrl || downloadUrl, event);
              }
            });
          });
          entriesContainer.querySelectorAll(".entry-delete-btn").forEach(btn => {
            btn.addEventListener("click", async () => {
              const tid = btn.dataset.templateId || "LEGACY";
              const confirmed = typeof confirm === "function"
                ? confirm(`Delete template ${tid} for ${productCode} / ${processCode}?`)
                : window.confirm(`Delete template ${tid} for ${productCode} / ${processCode}?`);
              if (!confirmed) return;
              const delUrl = tid === "LEGACY"
                ? `/api/admin/process-templates/${encodedProduct}/${encodedProcess}`
                : `/api/admin/process-templates/${encodedProduct}/${encodedProcess}/${encodeURIComponent(tid)}`;
              try {
                await fetchJson(delUrl, {method: "DELETE"});
                if (status) status.textContent = "Process Template deleted.";
                await syncTemplateStatus();
              } catch (err) {
                if (status) status.textContent = err.message;
              }
            });
          });
        }
      } catch (error) {
        if (currentStatus) currentStatus.textContent = error.message;
      }
    };
    void syncTemplateStatus();

    previewButton?.addEventListener("click", () => {
      if (typeof openProcessTemplatePreview === "function") {
        openProcessTemplatePreview({
          productCode,
          processCode,
          processName,
          downloadUrl,
        });
      }
    });

    downloadButton?.addEventListener("click", event => {
      if (typeof downloadProcessTemplate === "function") {
        downloadProcessTemplate(downloadUrl, event);
      }
    });

    deleteButton?.addEventListener("click", async () => {
      const confirmed = typeof confirm === "function"
        ? confirm(`Delete the uploaded template for ${productCode} / ${processCode}?`)
        : window.confirm(`Delete the uploaded template for ${productCode} / ${processCode}?`);
      if (!confirmed) return;
      deleteButton.disabled = true;
      if (status) status.textContent = "Deleting Process Template...";
      try {
        await fetchJson(
          `/api/admin/process-templates/${encodedProduct}/${encodedProcess}`,
          {method: "DELETE"},
        );
        if (status) status.textContent = "Process Template deleted.";
        await syncTemplateStatus();
      } catch (error) {
        deleteButton.disabled = false;
        if (status) status.textContent = error.message;
      }
    });

    button?.addEventListener("click", async () => {
      const files = [...(fileInput?.files || [])];
      if (!files.length) {
        if (status) status.textContent = "Choose an Excel template to upload.";
        return;
      }

      const form = new FormData();
      form.append("productCode", productCode);
      form.append("processCode", processCode);
      form.append("multi", "1");
      if (nameInput?.value.trim()) {
        form.append("templateName", nameInput.value.trim());
      }
      files.forEach(file => form.append("files", file));
      button.disabled = true;
      if (status) status.textContent = "Uploading and inspecting template(s)...";
      try {
        await fetchJson("/api/admin/process-templates", {
          method: "POST",
          body: form,
        });
        if (status) status.textContent = `${files.length} Process Template(s) uploaded and inspected.`;
        if (fileInput) fileInput.value = "";
        if (nameInput) nameInput.value = "";
        await syncTemplateStatus();
      } catch (error) {
        if (status) status.textContent = error.message;
      } finally {
        button.disabled = false;
      }
    });
  });
}


function _canManageCatalogAndGroups() {
  return typeof role === "string" && (role === "owner" || role === "admin");
}

function _ensureCatalogDialog(id, titleText) {
  let dialog = document.getElementById(id);
  if (!dialog) {
    dialog = document.createElement("dialog");
    dialog.id = id;
    dialog.className = "catalog-modal";
    document.body.appendChild(dialog);
  }
  dialog.innerHTML = `
    <div class="catalog-modal-header">
      <h3 style="margin:0">${E(titleText)}</h3>
      <button type="button" class="catalog-modal-close">Close</button>
    </div>
    <div class="catalog-modal-body"></div>
  `;
  dialog.querySelector(".catalog-modal-close")?.addEventListener("click", () => dialog.close());
  return dialog;
}

async function openAddProductDialog(options = {}) {
  if (!_canManageCatalogAndGroups()) return;
  const dialog = _ensureCatalogDialog("addProductDialog", "Add Package / Product");
  const body = dialog.querySelector(".catalog-modal-body");
  body.innerHTML = '<div class="empty">Loading packages and products...</div>';
  if (!dialog.open) dialog.showModal?.();
  try {
    const [pkgResult, prodResult] = await Promise.all([
      fetchJson("/api/requirement/packages", {cache: "no-store"}),
      fetchJson("/api/requirement/products", {cache: "no-store"}),
    ]);
    const packages = pkgResult.packages || [];
    const products = prodResult.products || [];
    const preferredPackage = options.packageCode || "";
    body.innerHTML = `
      <form id="addProductForm" class="catalog-modal-form">
        <p class="muted" style="margin:0 0 10px">Select an existing Package or choose <b>+ Create new Package</b> to add both a new Package and Product.</p>
        <div class="form-grid">
          <label>Package
            <select id="newProductPackageSelect">
              ${packages.map(pkg => `
                <option value="${E(pkg.packageCode)}"${pkg.packageCode === preferredPackage ? " selected" : ""}>
                  ${E(pkg.packageName || pkg.packageCode)} (${E(pkg.packageCode)})
                </option>
              `).join("")}
              <option value="__NEW__">+ Create new Package</option>
            </select>
          </label>
          <label id="newPackageCodeLabel" class="${packages.length ? "hide" : ""}">New Package Code
            <input id="newPackageCodeInput" maxlength="64" placeholder="e.g. APM">
          </label>
          <label id="newPackageNameLabel" class="${packages.length ? "hide" : ""}">New Package Name
            <input id="newPackageNameInput" maxlength="160" placeholder="Optional display name">
          </label>
          <label>Product Code
            <input id="newProductCodeInput" maxlength="64" required placeholder="e.g. APM18">
          </label>
          <label>Product Name
            <input id="newProductNameInput" maxlength="160" required placeholder="e.g. APM18 Module">
          </label>
          <label>Copy Processes From (optional)
            <select id="newProductCloneSelect">
              <option value="">Start blank (add processes later)</option>
              ${products.map(prod => `
                <option value="${E(prod.productCode)}">
                  ${E(prod.productName || prod.productCode)} (${E(prod.productCode)})
                </option>
              `).join("")}
            </select>
          </label>
        </div>
        <div id="addProductFeedback" class="hide"></div>
        <div class="actions">
          <button type="button" onclick="document.getElementById('addProductDialog')?.close()">Cancel</button>
          <button type="submit" class="primary">Save Package / Product</button>
        </div>
      </form>
    `;
    const pkgSelect = document.getElementById("newProductPackageSelect");
    const toggleNewPkg = () => {
      const isNew = pkgSelect.value === "__NEW__" || !packages.length;
      document.getElementById("newPackageCodeLabel")?.classList.toggle("hide", !isNew);
      document.getElementById("newPackageNameLabel")?.classList.toggle("hide", !isNew);
    };
    pkgSelect.addEventListener("change", toggleNewPkg);
    toggleNewPkg();
    document.getElementById("addProductForm").addEventListener("submit", async event => {
      event.preventDefault();
      const feedback = document.getElementById("addProductFeedback");
      const isNewPkg = pkgSelect.value === "__NEW__" || !packages.length;
      const packageCode = isNewPkg
        ? document.getElementById("newPackageCodeInput").value.trim()
        : pkgSelect.value.trim();
      const packageName = isNewPkg
        ? document.getElementById("newPackageNameInput").value.trim()
        : "";
      const productCode = document.getElementById("newProductCodeInput").value.trim();
      const productName = document.getElementById("newProductNameInput").value.trim();
      const cloneFromProductCode = document.getElementById("newProductCloneSelect").value.trim();
      if (!packageCode || !productCode || !productName) {
        feedback.className = "system-message";
        feedback.textContent = "Package Code, Product Code, and Product Name are required.";
        return;
      }
      try {
        const created = await fetchJson("/api/requirements/products", {
          method: "POST",
          headers: {"Content-Type": "application/json"},
          body: JSON.stringify({
            packageCode,
            packageName,
            productCode,
            productName,
            cloneFromProductCode: cloneFromProductCode || undefined,
          }),
        });
        dialog.close();
        if (typeof options.onSuccess === "function") {
          await options.onSuccess(created.product);
        }
      } catch (error) {
        feedback.className = "system-message";
        feedback.textContent = error.message;
      }
    });
  } catch (error) {
    body.innerHTML = `<div class="system-message">${E(error.message)}</div>`;
  }
}

async function openAddProcessDialog(productCode, options = {}) {
  if (!_canManageCatalogAndGroups() || !productCode) return;
  const isTemporary = Boolean(options.temporary);
  const isEdit = options.mode === "edit" && Boolean(options.initialProcess);
  const initialProc = options.initialProcess || {};
  const canEditCode = !isEdit || Boolean(isTemporary && initialProc._temporary);
  const dialogTitle = isEdit
    ? `${isTemporary ? "Edit Request Process" : "Edit Process / Step"} — ${productCode}`
    : `${isTemporary ? "Add Temporary Process / Step (Request Only)" : "Add Process / Step"} — ${productCode}`;
  const dialog = _ensureCatalogDialog("addProcessDialog", dialogTitle);
  const body = dialog.querySelector(".catalog-modal-body");
  if (!dialog.open) dialog.showModal?.();
  try {
    const defaultOrder = Number(initialProc.ProcessOrder ?? options.nextOrder ?? 1);
    const submitLabel = isEdit ? "Save Changes" : (isTemporary ? "Add to This Request" : "Add Process");
    body.innerHTML = `
      <form id="addProcessForm" class="catalog-modal-form">
        ${isTemporary ? '<p class="muted" style="margin:0 0 8px">Temporary for this Request only — will not be saved to Data Requirements.</p>' : ""}
        <div class="form-grid">
          <label>Process Code
            <input id="newProcessCodeInput" maxlength="64" required placeholder="e.g. FINAL_AOI"
              value="${E(initialProc.ProcessCode || "")}"${canEditCode ? "" : " readonly"}>
          </label>
          <label>Process Name
            <input id="newProcessNameInput" maxlength="160" required placeholder="e.g. FINAL AOI"
              value="${E(initialProc.ProcessName || "")}">
          </label>
          <label>Process Order
            <input id="newProcessOrderInput" type="number" min="1" max="9999" value="${defaultOrder}" required>
          </label>
        </div>
        ${isEdit ? "" : `
          <div class="catalog-items-header">
            <h4 style="margin:8px 0">Initial Data Items (optional)</h4>
            <button type="button" id="addProcessItemRowBtn">+ Add Data Item</button>
          </div>
          <div class="wrap">
            <table>
              <thead>
                <tr><th>Data Code</th><th>Data Name</th><th>Type</th><th>Sample Size</th><th>LSL</th><th>Target</th><th>USL</th><th>Unit</th><th></th></tr>
              </thead>
              <tbody id="newProcessItemsBody"></tbody>
            </table>
          </div>
          <div class="add-process-template-section" style="margin-top:10px">
            <h4 style="margin:6px 0">Excel Template(s) (optional)</h4>
            <div class="add-process-template-box">
              <input id="newProcessTemplateName" type="text" maxlength="120" placeholder="Optional template name">
              <input id="newProcessTemplateFiles" type="file" multiple accept=".xlsx,.xlsm">
            </div>
            <div class="muted" style="margin-top:4px;font-size:12px">Optional: attach one or more .xlsx / .xlsm templates for this process.</div>
          </div>
        `}
        <div id="addProcessFeedback" class="hide"></div>
        <div class="actions">
          <button type="button" onclick="document.getElementById('addProcessDialog')?.close()">Cancel</button>
          <button type="submit" class="primary">${submitLabel}</button>
        </div>
      </form>
    `;
    const itemsBody = document.getElementById("newProcessItemsBody");
    const appendItemRow = () => {
      if (!itemsBody) return;
      itemsBody.insertAdjacentHTML("beforeend", `
        <tr class="new-process-item-row">
          <td><input data-field="DataCode" maxlength="64" placeholder="CODE"></td>
          <td><input data-field="DataName" maxlength="160" placeholder="Name"></td>
          <td>
            <select data-field="DataType">
              <option value="NUMBER">NUMBER</option>
              <option value="PASS_FAIL">PASS_FAIL</option>
              <option value="TEXT">TEXT</option>
            </select>
          </td>
          <td><input data-field="SampleSize" maxlength="120" value="30"></td>
          <td><input data-field="LSL" maxlength="40"></td>
          <td><input data-field="Target" maxlength="40"></td>
          <td><input data-field="USL" maxlength="40"></td>
          <td><input data-field="StandardUnit" maxlength="40" placeholder="um"></td>
          <td><button type="button" onclick="this.closest('tr').remove()">Remove</button></td>
        </tr>
      `);
    };
    const _uploadNewProcessTemplates = async (targetProductCode, targetProcessCode) => {
      const fileInput = document.getElementById("newProcessTemplateFiles");
      const nameInput = document.getElementById("newProcessTemplateName");
      const files = [...(fileInput?.files || [])];
      if (!files.length) return [];
      for (const file of files) {
        if (!/\.(xlsx|xlsm)$/i.test(String(file.name || ""))) {
          throw new Error("Template files must be .xlsx or .xlsm.");
        }
      }
      const formData = new FormData();
      formData.append("productCode", targetProductCode);
      formData.append("processCode", targetProcessCode);
      formData.append("multi", "1");
      if (nameInput?.value.trim()) {
        formData.append("templateName", nameInput.value.trim());
      }
      files.forEach(file => formData.append("files", file));
      const uploadResult = await fetchJson("/api/admin/process-templates", {
        method: "POST",
        body: formData,
      });
      return (Array.isArray(uploadResult?.templates) ? uploadResult.templates : [])
        .map(tpl => String(tpl.templateId || "").trim())
        .filter(Boolean);
    };
    document.getElementById("addProcessItemRowBtn")?.addEventListener("click", appendItemRow);
    document.getElementById("addProcessForm").addEventListener("submit", async event => {
      event.preventDefault();
      const feedback = document.getElementById("addProcessFeedback");
      const processCode = document.getElementById("newProcessCodeInput").value.trim().toUpperCase();
      const processName = document.getElementById("newProcessNameInput").value.trim();
      const processOrder = Number(document.getElementById("newProcessOrderInput").value || 1);
      const groupCode = "DEFAULT";
      const items = itemsBody
        ? [...itemsBody.querySelectorAll(".new-process-item-row")].map(row => {
            const entry = {};
            row.querySelectorAll("[data-field]").forEach(el => {
              entry[el.dataset.field] = el.value.trim();
            });
            return entry;
          }).filter(item => item.DataCode)
        : (initialProc.DataCollection || []);
      if (!processCode || !processName) {
        feedback.className = "system-message";
        feedback.textContent = "Process Code and Process Name are required.";
        return;
      }
      if (!/^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$/.test(processCode)) {
        feedback.className = "system-message";
        feedback.textContent = "Process Code can only use letters, digits, '_', '-', and '.'.";
        return;
      }
      if (isTemporary) {
        const existingCodes = Array.isArray(options.existingCodes) ? options.existingCodes : [];
        const originalCode = String(initialProc.ProcessCode || "").trim().toUpperCase();
        if (
          existingCodes.some(c => String(c || "").trim().toUpperCase() === processCode)
          && (!isEdit || processCode !== originalCode)
        ) {
          feedback.className = "system-message";
          feedback.textContent = `Process '${processCode}' is already present in this Request.`;
          return;
        }
        let uploadedIds = [];
        if (!isEdit) {
          try {
            uploadedIds = await _uploadNewProcessTemplates(productCode, processCode);
          } catch (error) {
            feedback.className = "system-message";
            feedback.textContent = error.message;
            return;
          }
        }
        const tempPayload = {
          ...initialProc,
          ProcessCode: processCode,
          ProcessName: processName,
          ProcessOrder: processOrder,
          DataCollection: items.map(item => ({
            DataCode: String(item.DataCode || "").trim().toUpperCase(),
            DataName: String(item.DataName || item.DataCode || "").trim(),
            DataType: item.DataType || "NUMBER",
            SampleLevel: item.SampleLevel || "UNIT",
            SampleSize: item.SampleSize || "30",
            LSL: item.LSL ?? "",
            Target: item.Target ?? "",
            USL: item.USL ?? "",
            ExpectedValue: item.ExpectedValue ?? "",
            StandardUnit: item.StandardUnit ?? "",
          })),
          _preselectedTemplateIds: uploadedIds,
          _temporary: isEdit ? Boolean(initialProc._temporary) : true,
        };
        dialog.close();
        if (typeof options.onTemporarySubmit === "function") {
          await options.onTemporarySubmit(tempPayload);
        }
        return;
      }
      try {
        let result;
        if (isEdit) {
          result = await fetchJson(
            `/api/requirements/products/${encodeURIComponent(productCode)}/processes/${encodeURIComponent(initialProc.ProcessCode || processCode)}`,
            {
              method: "PUT",
              headers: {"Content-Type": "application/json"},
              body: JSON.stringify({processName, processOrder}),
            }
          );
        } else {
          result = await fetchJson(
            `/api/requirements/products/${encodeURIComponent(productCode)}/processes`,
            {
              method: "POST",
              headers: {"Content-Type": "application/json"},
              body: JSON.stringify({processCode, processName, processOrder, groupCode, items}),
            }
          );
          await _uploadNewProcessTemplates(productCode, processCode);
        }
        dialog.close();
        if (typeof options.onSuccess === "function") {
          await options.onSuccess(result.process);
        }
      } catch (error) {
        feedback.className = "system-message";
        feedback.textContent = error.message;
      }
    });
  } catch (error) {
    body.innerHTML = `<div class="system-message">${E(error.message)}</div>`;
  }
}

function openEditProcessDialog(productCode, processObj, options = {}) {
  return openAddProcessDialog(productCode, {
    ...options,
    mode: "edit",
    initialProcess: processObj,
  });
}

async function deletePermanentProcess(productCode, processCode, processName = "") {
  if (!_canManageCatalogAndGroups() || !productCode || !processCode) return;
  const label = processName ? `${processName} (${processCode})` : processCode;
  const confirmed = typeof confirm === "function"
    ? confirm(`Permanently delete process "${label}" from Data Requirements for ${productCode}?`)
    : window.confirm(`Permanently delete process "${label}" from Data Requirements for ${productCode}?`);
  if (!confirmed) return;
  try {
    await fetchJson(
      `/api/requirements/products/${encodeURIComponent(productCode)}/processes/${encodeURIComponent(processCode)}`,
      {method: "DELETE"}
    );
    await reqSearch();
  } catch (error) {
    alert(error.message);
  }
}

function processRequirement(processes, productCode) {
  return `
    ${_canManageCatalogAndGroups() ? `
      <div class="actions" style="justify-content:flex-end;margin-bottom:8px">
        <button type="button" onclick="openAddProcessDialog(${J(productCode)}, {nextOrder: ${processes.length + 1}, onSuccess: () => reqSearch()})">+ Add Process / Step</button>
      </div>
    ` : ""}
    <div class="accordion">
      ${processes.map(
        (process, index) => `
          <article>
            <div
              class="process-head"
              onclick="
                this.nextElementSibling
                  .classList.toggle('hide')
              "
            >
              <span class="name">
                ${index + 1}.
                ${escapeHtml(process.ProcessName)}
              </span>
              ${_canManageCatalogAndGroups() ? `
                <span class="process-head-actions">
                  <button type="button" onclick="event.stopPropagation(); openEditProcessDialog(${J(productCode)}, {ProcessCode: ${J(process.ProcessCode)}, ProcessName: ${J(process.ProcessName)}, ProcessOrder: ${Number(process.ProcessOrder || index + 1)}}, {onSuccess: () => reqSearch()})">Edit</button>
                  <button type="button" class="danger" onclick="event.stopPropagation(); deletePermanentProcess(${J(productCode)}, ${J(process.ProcessCode)}, ${J(process.ProcessName)})">Delete</button>
                </span>
              ` : ""}
            </div>

            <div class="body hide">
              ${dataTable(
                process.DataCollection
              )}
              ${processDocumentActions(
                productCode,
                process.ProcessCode,
                process.ProcessName
              )}
            </div>
          </article>
        `
      ).join("")}
    </div>
  `;
}
