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
  const dialog = _ensureCatalogDialog("addProductDialog", "Add Product");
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
          <button type="submit" class="primary">Add Product</button>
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
  const dialog = _ensureCatalogDialog("addProcessDialog", `Add Process / Step — ${productCode}`);
  const body = dialog.querySelector(".catalog-modal-body");
  body.innerHTML = '<div class="empty">Loading process groups...</div>';
  if (!dialog.open) dialog.showModal?.();
  try {
    const groupData = await fetchJson("/api/process-groups", {cache: "no-store"});
    const groups = groupData.groups || [];
    const defaultOrder = Number(options.nextOrder || 1);
    body.innerHTML = `
      <form id="addProcessForm" class="catalog-modal-form">
        <div class="form-grid">
          <label>Process Code
            <input id="newProcessCodeInput" maxlength="64" required placeholder="e.g. FINAL_AOI">
          </label>
          <label>Process Name
            <input id="newProcessNameInput" maxlength="160" required placeholder="e.g. FINAL AOI">
          </label>
          <label>Process Order
            <input id="newProcessOrderInput" type="number" min="1" max="9999" value="${defaultOrder}" required>
          </label>
          <label>Process Group
            <select id="newProcessGroupSelect">
              ${groups.map(group => `
                <option value="${E(group.groupCode)}"${group.groupCode === "DEFAULT" ? " selected" : ""}>
                  ${E(group.groupName)} (${E(group.groupCode)})
                </option>
              `).join("")}
            </select>
          </label>
        </div>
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
        <div id="addProcessFeedback" class="hide"></div>
        <div class="actions">
          <button type="button" onclick="document.getElementById('addProcessDialog')?.close()">Cancel</button>
          <button type="submit" class="primary">Add Process</button>
        </div>
      </form>
    `;
    const itemsBody = document.getElementById("newProcessItemsBody");
    const appendItemRow = () => {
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
    document.getElementById("addProcessItemRowBtn").addEventListener("click", appendItemRow);
    document.getElementById("addProcessForm").addEventListener("submit", async event => {
      event.preventDefault();
      const feedback = document.getElementById("addProcessFeedback");
      const processCode = document.getElementById("newProcessCodeInput").value.trim().toUpperCase();
      const processName = document.getElementById("newProcessNameInput").value.trim();
      const processOrder = Number(document.getElementById("newProcessOrderInput").value || 1);
      const groupCode = document.getElementById("newProcessGroupSelect").value;
      const items = [...itemsBody.querySelectorAll(".new-process-item-row")].map(row => {
        const entry = {};
        row.querySelectorAll("[data-field]").forEach(el => {
          entry[el.dataset.field] = el.value.trim();
        });
        return entry;
      }).filter(item => item.DataCode);
      if (!processCode || !processName) {
        feedback.className = "system-message";
        feedback.textContent = "Process Code and Process Name are required.";
        return;
      }
      try {
        const result = await fetchJson(
          `/api/requirements/products/${encodeURIComponent(productCode)}/processes`,
          {
            method: "POST",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify({processCode, processName, processOrder, groupCode, items}),
          }
        );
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

function parseImportedProcessGroupsPayload(rawText) {
  if (typeof rawText !== "string" || !rawText.trim()) {
    throw new Error("Process group JSON file is empty.");
  }
  if (rawText.length > 1024 * 1024) {
    throw new Error("Process group JSON file exceeds 1 MB.");
  }
  let parsed;
  try {
    parsed = JSON.parse(rawText);
  } catch (error) {
    throw new Error(`Invalid JSON file: ${error.message}`);
  }
  const rawGroups = Array.isArray(parsed)
    ? parsed
    : (parsed && typeof parsed === "object" ? parsed.groups : null);
  if (!Array.isArray(rawGroups) || !rawGroups.length) {
    throw new Error("Imported JSON must contain a non-empty groups list.");
  }
  return rawGroups.map((raw, index) => {
    if (!raw || typeof raw !== "object" || Array.isArray(raw)) {
      throw new Error(`Imported group at index ${index} must be an object.`);
    }
    const groupCode = String(raw.groupCode || "").trim().toUpperCase();
    if (!groupCode) {
      throw new Error(`Imported group at index ${index} requires groupCode.`);
    }
    const groupName = String(raw.groupName || "").trim();
    if (!groupName) {
      throw new Error(`Group '${groupCode}' requires groupName.`);
    }
    const isDefault = groupCode === "DEFAULT" || Boolean(raw.isDefault);
    const processCodes = isDefault
      ? []
      : [...new Set(
        (Array.isArray(raw.processCodes) ? raw.processCodes : [])
          .map(code => String(code || "").trim().toUpperCase())
          .filter(Boolean)
      )];
    const rawRules = raw.rules && typeof raw.rules === "object" ? raw.rules : {};
    return {
      groupCode,
      groupName,
      description: String(raw.description || "").trim(),
      processCodes,
      isDefault,
      rules: {
        extraRequestFields: Array.isArray(rawRules.extraRequestFields)
          ? [...new Set(rawRules.extraRequestFields.map(v => String(v || "").trim()).filter(Boolean))]
          : [],
        templateProfiles: Array.isArray(rawRules.templateProfiles)
          ? [...new Set(rawRules.templateProfiles.map(v => String(v || "").trim().toUpperCase()).filter(Boolean))]
          : [],
        parserType: String(rawRules.parserType || "STANDARD_ANALYSIS_CONFIG").trim().toUpperCase() || "STANDARD_ANALYSIS_CONFIG",
        highlightTopBackMax: Boolean(rawRules.highlightTopBackMax),
      },
    };
  });
}

async function openProcessGroupsDialog(options = {}) {
  if (!_canManageCatalogAndGroups()) return;
  const dialog = _ensureCatalogDialog("processGroupsDialog", "Manage Process Groups & Rules");
  const body = dialog.querySelector(".catalog-modal-body");
  body.innerHTML = '<div class="empty">Loading process groups...</div>';
  if (!dialog.open) dialog.showModal?.();
  try {
    const data = await fetchJson("/api/process-groups", {cache: "no-store"});
    const groups = structuredClone(data.groups || []);
    const knownProcesses = data.knownProcesses || [];
    const knownCodesSet = new Set(
      knownProcesses.map(proc => String(proc?.processCode || "").trim().toUpperCase()).filter(Boolean)
    );
    const extraFields = data.availableExtraFields || [];
    const templateProfiles = data.availableTemplateProfiles || [];
    const filterQueries = new Map();
    let pendingNotice = "";

    const renderGroupsForm = () => {
      const assignedByCode = new Map();
      groups.forEach((group, groupIdx) => {
        if (group.groupCode === "DEFAULT") return;
        (group.processCodes || []).forEach(rawCode => {
          const code = String(rawCode || "").trim().toUpperCase();
          if (code && !assignedByCode.has(code)) {
            assignedByCode.set(code, {groupIdx, groupName: group.groupName || group.groupCode});
          }
        });
      });

      body.innerHTML = `
        <p class="muted">Group processes together to control request fields (such as Laserscribe), fixed Excel templates, and analysis rules. You can also export or import a JSON file without touching code.</p>
        <div id="processGroupsEditorList">
          ${groups.map((group, idx) => {
            const groupCodes = [...new Set(
              (group.processCodes || []).map(c => String(c || "").trim().toUpperCase()).filter(Boolean)
            )];
            const groupCodesSet = new Set(groupCodes);
            const customCodes = groupCodes.filter(code => !knownCodesSet.has(code));
            const filterValue = filterQueries.get(idx) || "";
            return `
            <section class="panel process-group-card" data-group-index="${idx}">
              <div class="form-grid">
                <label>Group Code
                  <input data-group-field="groupCode" value="${E(group.groupCode)}" ${group.groupCode === "DEFAULT" ? "readonly" : ""}>
                </label>
                <label>Group Name
                  <input data-group-field="groupName" value="${E(group.groupName)}">
                </label>
                <label class="full">Description
                  <input data-group-field="description" value="${E(group.description || "")}">
                </label>
              </div>
              ${group.groupCode === "DEFAULT" ? '<p class="muted">Applies automatically to any process not listed in another group.</p>' : `
                <div class="process-group-picker" data-picker-group="${idx}">
                  <b>Assigned Processes</b>
                  <input type="search" class="process-group-filter" data-group-index="${idx}"
                    value="${E(filterValue)}"
                    placeholder="Filter processes by code or name..."
                    aria-label="Filter processes for ${E(group.groupName || group.groupCode)}">
                  ${knownProcesses.length ? `
                    <div class="process-group-checkbox-grid">
                      ${knownProcesses.map(proc => {
                        const procCode = String(proc.processCode || "").trim().toUpperCase();
                        const procName = String(proc.processName || procCode);
                        const checked = groupCodesSet.has(procCode);
                        const assignedOther = assignedByCode.get(procCode);
                        const otherName = assignedOther && assignedOther.groupIdx !== idx
                          ? assignedOther.groupName
                          : "";
                        return `
                          <label class="process-group-option" data-search="${E((procName + " " + procCode).toLowerCase())}">
                            <input type="checkbox" data-group-process="${E(procCode)}"
                              data-group-index="${idx}"${checked ? " checked" : ""}>
                            <span>
                              ${E(procName)} <small class="muted">(${E(procCode)})</small>
                              <small class="process-group-assigned-hint${otherName ? "" : " hide"}"
                                data-hint-process="${E(procCode)}" data-group-index="${idx}">${otherName ? `(in ${E(otherName)})` : ""}</small>
                            </span>
                          </label>
                        `;
                      }).join("")}
                    </div>
                  ` : '<p class="muted">No catalog processes loaded yet. Enter process codes below.</p>'}
                  <label>Additional Process Codes (optional, comma-separated)
                    <input data-group-field="customProcessCodes" value="${E(customCodes.join(", "))}"
                      placeholder="e.g. CUSTOM_STEP_1, CUSTOM_STEP_2" list="knownProcessCodesList">
                  </label>
                </div>
              `}
              <div class="process-group-rules-grid">
                <div>
                  <b>Extra Request Fields</b>
                  ${extraFields.map(field => `
                    <label>
                      <input type="checkbox" data-rule-extra="${E(field.code)}"
                        ${(group.rules?.extraRequestFields || []).includes(field.code) ? "checked" : ""}>
                      ${E(field.label)}
                    </label>
                  `).join("")}
                </div>
                <div>
                  <b>Fixed Excel Templates</b>
                  ${templateProfiles.map(profile => `
                    <label>
                      <input type="checkbox" data-rule-profile="${E(profile.code)}"
                        ${(group.rules?.templateProfiles || []).includes(profile.code) ? "checked" : ""}>
                      ${E(profile.label)}
                    </label>
                  `).join("")}
                </div>
                <div>
                  <b>Analysis Parser</b>
                  <select data-rule-parser>
                    <option value="STANDARD_ANALYSIS_CONFIG"${group.rules?.parserType !== "CHIPPING_FIXED_FORM" ? " selected" : ""}>Standard (_AnalysisConfig)</option>
                    <option value="CHIPPING_FIXED_FORM"${group.rules?.parserType === "CHIPPING_FIXED_FORM" ? "selected" : ""}>Chipping Fixed Form (Standard / Backside Length)</option>
                  </select>
                  <label>
                    <input type="checkbox" data-rule-highlight
                      ${group.rules?.highlightTopBackMax ? "checked" : ""}>
                    Highlight Top / Back Side Max &amp; Spec Verdict
                  </label>
                </div>
              </div>
              ${group.groupCode === "DEFAULT" ? "" : `<div class="actions"><button type="button" class="danger" data-remove-group="${idx}">Remove Group</button></div>`}
            </section>
          `;
          }).join("")}
        </div>
        <datalist id="knownProcessCodesList">
          ${knownProcesses.map(proc => `<option value="${E(proc.processCode)}">${E(proc.processName)}</option>`).join("")}
        </datalist>
        <div id="processGroupsFeedback" class="${pendingNotice ? "system-message" : "hide"}">${pendingNotice ? E(pendingNotice) : ""}</div>
        <div class="actions" style="flex-wrap:wrap">
          <button type="button" id="addProcessGroupCardBtn">+ Add Group</button>
          <button type="button" id="exportProcessGroupsBtn">Export JSON</button>
          <button type="button" id="importProcessGroupsBtn">Import JSON</button>
          <input type="file" id="importProcessGroupsFile" accept=".json,application/json" class="hide">
          <button type="button" onclick="document.getElementById('processGroupsDialog')?.close()">Cancel</button>
          <button type="button" class="primary" id="saveProcessGroupsBtn">Save Process Groups</button>
        </div>
      `;

      const applyProcessFilter = (groupIdx, query) => {
        const needle = String(query || "").trim().toLowerCase();
        body.querySelectorAll(`.process-group-card[data-group-index="${groupIdx}"] .process-group-option`)
          .forEach(option => {
            const hay = option.dataset.search || "";
            option.classList.toggle("hide", Boolean(needle) && !hay.includes(needle));
          });
      };

      const syncProcessAssignmentHints = () => {
        const ownerByCode = new Map();
        body.querySelectorAll(".process-group-card").forEach(card => {
          const idx = Number(card.dataset.groupIndex);
          const groupCode = card.querySelector('[data-group-field="groupCode"]')?.value.trim().toUpperCase() || "";
          if (groupCode === "DEFAULT") return;
          const groupName = card.querySelector('[data-group-field="groupName"]')?.value.trim() || groupCode;
          card.querySelectorAll("[data-group-process]:checked").forEach(cb => {
            const code = String(cb.dataset.groupProcess || "").trim().toUpperCase();
            if (code && !ownerByCode.has(code)) {
              ownerByCode.set(code, {groupIdx: idx, groupName});
            }
          });
        });
        body.querySelectorAll(".process-group-assigned-hint").forEach(hint => {
          const idx = Number(hint.dataset.groupIndex);
          const code = String(hint.dataset.hintProcess || "").trim().toUpperCase();
          const owner = ownerByCode.get(code);
          if (owner && owner.groupIdx !== idx) {
            hint.textContent = `(in ${owner.groupName})`;
            hint.classList.remove("hide");
          } else {
            hint.textContent = "";
            hint.classList.add("hide");
          }
        });
      };

      const readDomGroups = () => [...body.querySelectorAll(".process-group-card")].map(card => {
        const groupCode = card.querySelector('[data-group-field="groupCode"]')?.value.trim().toUpperCase() || "";
        const groupName = card.querySelector('[data-group-field="groupName"]')?.value.trim() || groupCode;
        const description = card.querySelector('[data-group-field="description"]')?.value.trim() || "";
        const checkedCodes = [...card.querySelectorAll("[data-group-process]:checked")]
          .map(el => String(el.dataset.groupProcess || "").trim().toUpperCase())
          .filter(Boolean);
        const rawCustomCodes = card.querySelector('[data-group-field="customProcessCodes"]')?.value || "";
        const customCodes = rawCustomCodes.split(",").map(s => s.trim().toUpperCase()).filter(Boolean);
        const processCodes = groupCode === "DEFAULT"
          ? []
          : [...new Set([...checkedCodes, ...customCodes])];
        const extra = [...card.querySelectorAll("[data-rule-extra]:checked")].map(el => el.dataset.ruleExtra);
        const profiles = [...card.querySelectorAll("[data-rule-profile]:checked")].map(el => el.dataset.ruleProfile);
        const parserType = card.querySelector("[data-rule-parser]")?.value || "STANDARD_ANALYSIS_CONFIG";
        const highlightTopBackMax = Boolean(card.querySelector("[data-rule-highlight]")?.checked);
        return {
          groupCode,
          groupName,
          description,
          processCodes,
          isDefault: groupCode === "DEFAULT",
          rules: {
            extraRequestFields: extra,
            templateProfiles: profiles,
            parserType,
            highlightTopBackMax,
          },
        };
      });

      body.querySelectorAll(".process-group-filter").forEach(input => {
        const idx = Number(input.dataset.groupIndex);
        applyProcessFilter(idx, input.value);
        input.addEventListener("input", () => {
          filterQueries.set(idx, input.value);
          applyProcessFilter(idx, input.value);
        });
      });

      body.querySelectorAll("[data-group-process]").forEach(cb => {
        cb.addEventListener("change", () => {
          const targetIdx = Number(cb.dataset.groupIndex);
          const procCode = String(cb.dataset.groupProcess || "").trim().toUpperCase();
          if (cb.checked && procCode) {
            body.querySelectorAll("[data-group-process]:checked").forEach(other => {
              if (
                Number(other.dataset.groupIndex) !== targetIdx
                && String(other.dataset.groupProcess || "").trim().toUpperCase() === procCode
              ) {
                other.checked = false;
              }
            });
          }
          syncProcessAssignmentHints();
        });
      });

      body.querySelectorAll("[data-remove-group]").forEach(btn => {
        btn.addEventListener("click", () => {
          pendingNotice = "";
          const current = readDomGroups();
          current.splice(Number(btn.dataset.removeGroup), 1);
          groups.splice(0, groups.length, ...current);
          renderGroupsForm();
        });
      });
      document.getElementById("addProcessGroupCardBtn").addEventListener("click", () => {
        pendingNotice = "";
        const current = readDomGroups();
        const defIdx = current.findIndex(g => g.groupCode === "DEFAULT");
        const newGroup = {
          groupCode: `GROUP_${current.length + 1}`,
          groupName: "New Process Group",
          description: "",
          processCodes: [],
          isDefault: false,
          rules: {
            extraRequestFields: [],
            templateProfiles: [],
            parserType: "STANDARD_ANALYSIS_CONFIG",
            highlightTopBackMax: false,
          },
        };
        if (defIdx >= 0) current.splice(defIdx, 0, newGroup);
        else current.push(newGroup);
        groups.splice(0, groups.length, ...current);
        renderGroupsForm();
      });
      document.getElementById("exportProcessGroupsBtn").addEventListener("click", () => {
        const exported = JSON.stringify({version: 1, groups: readDomGroups()}, null, 2);
        const blob = new Blob([exported], {type: "application/json"});
        const url = URL.createObjectURL(blob);
        const link = document.createElement("a");
        link.href = url;
        link.download = "process_groups.json";
        document.body.appendChild(link);
        link.click();
        link.remove();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
      });
      const importInput = document.getElementById("importProcessGroupsFile");
      document.getElementById("importProcessGroupsBtn").addEventListener("click", () => {
        importInput?.click();
      });
      importInput?.addEventListener("change", async () => {
        const file = importInput.files?.[0];
        importInput.value = "";
        if (!file) return;
        const feedback = document.getElementById("processGroupsFeedback");
        try {
          if (file.size > 1024 * 1024) {
            throw new Error("Process group JSON file exceeds 1 MB.");
          }
          const rawText = await file.text();
          const imported = parseImportedProcessGroupsPayload(rawText);
          groups.splice(0, groups.length, ...imported);
          pendingNotice = "Imported process groups. Review changes and click Save Process Groups to apply.";
          renderGroupsForm();
        } catch (error) {
          feedback.className = "system-message";
          feedback.textContent = error.message;
        }
      });
      document.getElementById("saveProcessGroupsBtn").addEventListener("click", async () => {
        const feedback = document.getElementById("processGroupsFeedback");
        const updated = readDomGroups();
        try {
          const saved = await fetchJson("/api/process-groups", {
            method: "PUT",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify({groups: updated}),
          });
          dialog.close();
          if (typeof options.onSuccess === "function") {
            await options.onSuccess(saved.groups);
          }
        } catch (error) {
          feedback.className = "system-message";
          feedback.textContent = error.message;
        }
      });
    };

    renderGroupsForm();
  } catch (error) {
    body.innerHTML = `<div class="system-message">${E(error.message)}</div>`;
  }
}


function processRequirement(processes, productCode) {
  return `
    ${_canManageCatalogAndGroups() ? `
      <div class="actions" style="justify-content:flex-end;margin-bottom:8px">
        <button type="button" onclick="openAddProcessDialog(${J(productCode)}, {nextOrder: ${processes.length + 1}, onSuccess: () => reqSearch()})">+ Add Process / Step</button>
        <button type="button" onclick="openProcessGroupsDialog({onSuccess: () => reqSearch()})">Process Groups</button>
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
