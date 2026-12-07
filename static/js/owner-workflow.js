let ownerSuggestionRequest = 0;
let ownerSuggestionTimer = null;
let ownerPackageRequest = 0;
let ownerPackageSelection = "";

function ownerCreate(button) {
  workspaceListSequence++;
  requestDetailSequence++;
  closeRequestDrawer();
  navOn(button);

  document.getElementById(
    "work"
  ).innerHTML = `
    <div class="panel requirement-panel owner-create-panel">
      <h3 class="owner-create-message">Create Request</h3>
      <div class="form-grid owner-create-selectors">
        <label>Package
          <select id="ownerPackageSelect" onchange="loadOwnerPackageProducts(this.value)">
            <option value="">Select a Package</option>
          </select>
        </label>
        <label>Product
          <select id="ownerProductSelect" onchange="ownerProductSearch()" disabled>
            <option value="">Select a Product</option>
          </select>
        </label>
      </div>
      ${typeof role === "string" && (role === "owner" || role === "admin") ? `
        <div class="actions" style="margin-bottom:10px">
          <button type="button" onclick="openAddProductDialog({packageCode: ownerPackageSelection, onSuccess: async prod => { ownerPackageSelection = prod.packageCode; ownerLastQuery = prod.productCode; await loadOwnerPackages(); }})">+ Add Product</button>
          <button type="button" onclick="openProcessGroupsDialog({onSuccess: () => { if (ownerLastQuery) ownerProductSearch(); }})">Manage Process Groups</button>
        </div>
      ` : ""}
      <div id="ownerResult"></div>
    </div>
  `;
  loadOwnerPackages();
}

async function loadOwnerPackages() {
  const select = document.getElementById("ownerPackageSelect");
  if (!select) return;
  try {
    const result = await fetchJson("/api/requirement/packages", {cache: "no-store"});
    select.innerHTML = `<option value="">Select a Package</option>${
      (result.packages || []).map(item =>
        `<option value="${E(item.packageCode)}">${E(item.packageName)} (${E(item.packageCode)})</option>`
      ).join("")
    }`;
    const preferredPackage = ownerPackageSelection
      || productData?.package?.PackageCode
      || "";
    if (preferredPackage) {
      select.value = preferredPackage;
      await loadOwnerPackageProducts(preferredPackage);
    }
  } catch (error) {
    document.getElementById("ownerResult").innerHTML =
      `<div class="system-message">${E(error.message)}</div>`;
  }
}

function toggleOwnerProcess(button) {
  const body = button.nextElementSibling;
  if (!body) return;
  const expanded = body.classList.toggle("hide") === false;
  button.setAttribute("aria-expanded", String(expanded));
  const chevron = button.querySelector(".owner-process-chevron");
  if (chevron) chevron.textContent = expanded ? "⌃" : "⌄";
}

async function loadOwnerPackageProducts(packageCode) {
  const requestId = ++ownerPackageRequest;
  ownerPackageSelection = packageCode;
  productData = null;
  const select = document.getElementById("ownerProductSelect");
  const output = document.getElementById("ownerResult");
  if (!select || !output) return;
  select.disabled = true;
  select.innerHTML = '<option value="">Loading Products...</option>';
  output.innerHTML = "";
  if (!packageCode) {
    select.innerHTML = '<option value="">Select a Product</option>';
    return;
  }
  try {
    const result = await fetchJson(
      "/api/requirement/products?packageCode=" + encodeURIComponent(packageCode),
      {cache: "no-store"}
    );
    if (
      requestId !== ownerPackageRequest
      || document.getElementById("ownerProductSelect") !== select
    ) return;
    select.innerHTML = `<option value="">Select a Product</option>${
      (result.products || []).map(item =>
        `<option value="${E(item.productCode)}">${E(item.productName || item.productCode)} (${E(item.productCode)})</option>`
      ).join("")
    }`;
    select.disabled = false;
    if (ownerLastQuery && [...select.options].some(option => option.value === ownerLastQuery)) {
      select.value = ownerLastQuery;
      await ownerProductSearch();
    }
  } catch (error) {
    select.innerHTML = '<option value="">Select a Product</option>';
    output.innerHTML = `<div class="system-message">${E(error.message)}</div>`;
  }
}

async function loadOwnerProductSuggestions(value) {
  const query = value.trim();
  const suggestions = document.getElementById("ownerSuggestions");
  clearTimeout(ownerSuggestionTimer);
  const requestId = ++ownerSuggestionRequest;
  if (!suggestions || !query) {
    if (suggestions) {
      suggestions.innerHTML = "";
      suggestions.classList.add("hide");
    }
    return;
  }
  ownerSuggestionTimer = setTimeout(async () => {
    try {
      const result = await fetchJson(
        "/api/requirement/products?q=" + encodeURIComponent(query),
        {cache: "no-store"}
      );
      if (
        requestId !== ownerSuggestionRequest
        || !document.getElementById("ownerSuggestions")
      ) {
        return;
      }
      const products = result.products || [];
      suggestions.innerHTML = "";
      if (!products.length) {
        suggestions.classList.add("hide");
        return;
      }
      products.forEach(product => {
        const option = document.createElement("button");
        option.type = "button";
        option.className = "requirement-suggestion";
        option.textContent = product.productName
          ? `${product.productCode} - ${product.productName}`
          : product.productCode;
        option.addEventListener("mousedown", event => {
          event.preventDefault();
          document.getElementById("ownerSearch").value =
            product.productCode;
          suggestions.classList.add("hide");
          ownerProductSearch();
        });
        suggestions.appendChild(option);
      });
      suggestions.classList.remove("hide");
    } catch (error) {
      console.error("Unable to load Product suggestions.", error);
      suggestions.classList.add("hide");
    }
  }, 150);
}


async function returnToProcessList() {
  const createButton = (
    findOwnerCreateButton()
    || document.querySelector(
      "#roleNav button"
    )
  );

  ownerCreate(createButton);
}


async function returnToRequestList() {
  const status = (
    navigationState.listStatus
    ?? ""
  );

  await   listRequestGroups(
    status,
    findRequestListButton(status)
  );
}


async function goBackFromRequest() {
  if (
    navigationState.source
    === "owner-process-list"
  ) {
    await returnToProcessList();
    return;
  }

  if (
    navigationState.source
    === "request-list"
  ) {
    await returnToRequestList();
    return;
  }

  renderRoleNav();
}


async function ownerProductSearch() {
  const productSelect = document.getElementById("ownerProductSelect");

  const output =
    document.getElementById(
      "ownerResult"
    );

  if (!output) {
    return;
  }

  const query = productSelect?.value || ownerLastQuery;

  if (!query) {
    output.innerHTML = `
      <div class="system-message">
        Please enter a Package or Product.
      </div>
    `;

    return;
  }

  ownerLastQuery = query;

  output.innerHTML = `
    <div class="muted">Loading Product and Requests...</div>
  `;

  try {
    const requirement =
      await getRequirement(query);

    if (
      requirement.status
      === "NOT_FOUND"
    ) {
      output.innerHTML = `
        <p class="owner-create-message">
          ${E(requirement.message)}
        </p>
      `;

      return;
    }

    if (
      requirement.entityType
      === "PACKAGE"
    ) {
      output.innerHTML = `
        <h3 class="owner-create-message">Products</h3>

        <div class="controls owner-create-message">
          ${requirement.products.map(
            product => `
              <button
                type="button"
                onclick="ownerLastQuery=${J(product.ProductCode)}; const select = document.getElementById('ownerProductSelect'); if (select) select.value = ${J(product.ProductCode)}; ownerProductSearch();"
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

    productData = requirement;
    ownerPackageSelection = requirement.package?.PackageCode || ownerPackageSelection;

    ownerLastQuery = (
      requirement.product.ProductCode
    );

    output.innerHTML = `
      ${productHeader(requirement)}

      <div class="actions" style="justify-content:flex-end">
        ${typeof role === "string" && (role === "owner" || role === "admin") ? `
          <button
            type="button"
            onclick="openAddProcessDialog(${J(requirement.product.ProductCode)}, {nextOrder: ${(requirement.processes || []).length + 1}, onSuccess: () => ownerProductSearch()})"
          >
            + Add Process / Step
          </button>
        ` : ""}
        <button
          type="button"
          class="primary"
          onclick="openCombinedRequestBuilder()"
        >
          Create Request
        </button>
      </div>

      <div class="accordion">
        ${requirement.processes.map(
          (process, index) => {
            const groupBadge = process?.ProcessGroup?.groupCode && process.ProcessGroup.groupCode !== "DEFAULT"
              ? ` <span class="tag">${E(process.ProcessGroup.groupName)}</span>`
              : "";
            return `
              <article>
                <button
                  type="button"
                  class="owner-process-toggle"
                  aria-expanded="false"
                  onclick="toggleOwnerProcess(this)"
                >
                  <span class="name">
                    ${index + 1}.
                    ${E(process.ProcessName)}${groupBadge}
                  </span>
                  <span class="owner-process-chevron" aria-hidden="true">⌄</span>
                </button>

                <div class="body hide">
                  ${dataTable(
                    process.DataCollection
                  )}
                  ${processTemplateDownload(
                    requirement.product.ProductCode,
                    process.ProcessCode
                  )}
                </div>
              </article>
            `;
          }
        ).join("")}
      </div>
    `;
    void syncOwnerProcessTemplateDownloads(output, requirement.product.ProductCode);
  } catch (error) {
    output.innerHTML = `
      <div class="system-message">
        ${E(error.message)}
      </div>
    `;
  }
}

async function syncOwnerProcessTemplateDownloads(container, productCode) {
  if (typeof fetchJson !== "function" || !container || !productCode) return;
  const actions = [...(container.querySelectorAll?.(".process-template-action") || [])];
  if (!actions.length) return;
  const normalizedProduct = String(productCode).trim().toLowerCase();
  try {
    const data = await fetchJson("/api/admin/process-templates", {cache: "no-store"});
    const templates = Array.isArray(data?.templates) ? data.templates : [];
    const byProcess = new Map(
      templates
        .filter(item => String(item.productCode || "").trim().toLowerCase() === normalizedProduct)
        .map(item => [String(item.processCode || "").trim().toLowerCase(), item])
    );
    actions.forEach(action => {
      const processCode = String(action.dataset?.templateProcess || "").trim().toLowerCase();
      const match = byProcess.get(processCode);
      const button = action.querySelector(".process-template-download-trigger");
      const status = action.querySelector(".process-template-action-status");
      if (button) {
        button.disabled = !match;
        button.title = match
          ? (match.fileName || "Download Excel Template")
          : "No template uploaded for this process";
      }
      if (status) {
        status.textContent = match ? "" : "No template uploaded";
      }
    });
  } catch (error) {
    console.error("Unable to check process templates.", error);
    actions.forEach(action => {
      const button = action.querySelector(".process-template-download-trigger");
      const status = action.querySelector(".process-template-action-status");
      if (button) button.disabled = true;
      if (status) status.textContent = "";
    });
  }
}
