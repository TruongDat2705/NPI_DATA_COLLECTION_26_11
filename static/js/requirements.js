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
          <h4>Process Template</h4>
          <span class="process-template-current-status muted" role="status">Checking template...</span>
        </div>
        <div class="process-template-manage-actions">
          <button class="process-template-preview-button" type="button" disabled>Preview Template</button>
          <button class="process-template-download-button" type="button" disabled>Download Template</button>
          <button class="process-template-delete-button danger" type="button" disabled>Delete Template</button>
        </div>
      </div>
      <div class="process-template-upload-controls">
        <label>
          Excel Template (.xlsx, .xlsm)
          <input class="process-template-file" type="file"
            accept=".xlsx,.xlsm"
            aria-label="Choose Process Template for ${escapeHtml(processCode)}">
        </label>
        <button class="process-template-upload-button" type="button">
          Upload Process Template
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
    const button = upload.querySelector(".process-template-upload-button");
    const status = upload.querySelector(".process-template-upload-status");
    const currentStatus = upload.querySelector(".process-template-current-status");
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
        if (previewButton) previewButton.disabled = !available;
        if (downloadButton) downloadButton.disabled = !available;
        if (deleteButton) deleteButton.disabled = !available;
        if (currentStatus) {
          currentStatus.textContent = available
            ? [
                result.fileName || "Template uploaded",
                result.uploadedBy ? `Uploaded by ${result.uploadedBy}` : "",
              ].filter(Boolean).join(" · ")
            : "No template uploaded yet.";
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
      const file = fileInput?.files?.[0];
      if (!file) {
        if (status) status.textContent = "Choose an Excel template to upload.";
        return;
      }

      const form = new FormData();
      form.append("file", file);
      form.append("productCode", productCode);
      form.append("processCode", processCode);
      button.disabled = true;
      if (status) status.textContent = "Uploading Process Template...";
      try {
        await fetchJson("/api/admin/process-templates", {
          method: "POST",
          body: form,
        });
        if (status) status.textContent = "Process Template uploaded successfully.";
        if (fileInput) fileInput.value = "";
        await syncTemplateStatus();
      } catch (error) {
        if (status) status.textContent = error.message;
      } finally {
        button.disabled = false;
      }
    });
  });
}


function processRequirement(processes, productCode) {
  return `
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
