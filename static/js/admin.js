const $ = id => document.getElementById(id);
const E = value => String(value ?? "")
  .replaceAll("&", "&amp;")
  .replaceAll("<", "&lt;")
  .replaceAll(">", "&gt;")
  .replaceAll('"', "&quot;")
  .replaceAll("'", "&#039;");
const J = value => E(JSON.stringify(value ?? ""));

let currentAdminId = null;
let allAccounts = [];
let adminWorkQueueCounts = {pendingUsers: 0, pendingAccountChanges: 0, openTickets: 0};

async function api(url, options = {}) {
  const response = typeof csrfFetch === "function"
    ? await csrfFetch(url, options)
    : await fetch(url, {credentials: "same-origin", ...options});
  if (response.status === 401) {
    location.replace("/login");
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

function isCountBadgeDismissed(key) {
  try {
    return sessionStorage.getItem(`dismissed-count:${key}`) === "1";
  } catch (error) {
    console.error("Unable to read dismissed count badge state.", error);
    return false;
  }
}

function dismissCountBadge(key) {
  try {
    sessionStorage.setItem(`dismissed-count:${key}`, "1");
  } catch (error) {
    console.error("Unable to save dismissed count badge state.", error);
  }
}

function setCountBadge(id, count) {
  const badge = $(id);
  if (!badge) return;
  const value = Number(count) || 0;
  const key = {usersTabCount: "admin:users", ticketsTabCount: "admin:tickets"}[id];
  badge.textContent = value > 99 ? "99+" : String(value);
  badge.hidden = value <= 0 || Boolean(key && isCountBadgeDismissed(key));
}

async function loadAdminWorkQueueCounts() {
  try {
    adminWorkQueueCounts = await api("/api/admin/work-queue-counts", {cache: "no-store"});
    setCountBadge("usersTabCount", adminWorkQueueCounts.pendingUsers);
    setCountBadge("accountChangesTabCount", adminWorkQueueCounts.pendingAccountChanges);
    setCountBadge("ticketsTabCount", adminWorkQueueCounts.openTickets);
  } catch (error) {
    console.error("Unable to load Admin work-queue counts.", error);
  }
}

async function verifyAdmin() {
  const data = await api("/api/me", {cache: "no-store"});
  const role = data.user?.role || data.user?.approved_role || data.user?.approvedRole;
  if (!data.user || role !== "ADMIN") {
    throw new Error("Administrator permission is required.");
  }
  if (data.user.mustChangePassword) {
    window.location.replace("/");
    return;
  }
  if (data.csrfToken && typeof setCsrfToken === "function") {
    setCsrfToken(data.csrfToken);
  }
  currentAdminId = Number(data.user.userId);
}

async function showTab(id, button, dismissBadge = false) {
  document.querySelectorAll(".admin-view").forEach(x => x.classList.add("hide"));
  document.querySelectorAll(".admin-layout > .tabs button").forEach(x => {
    x.classList.remove("on");
    x.removeAttribute("aria-current");
  });
  const section = $(id);
  if (!section) return;
  section.classList.remove("hide");
  button?.classList.add("on");
  button?.setAttribute("aria-current", "page");
  if (dismissBadge && ["users", "tickets"].includes(id)) {
    dismissCountBadge(`admin:${id}`);
  }
  setCountBadge("usersTabCount", adminWorkQueueCounts.pendingUsers);
  setCountBadge("accountChangesTabCount", adminWorkQueueCounts.pendingAccountChanges);
  setCountBadge("ticketsTabCount", adminWorkQueueCounts.openTickets);
  if (id === "users") {
    loadPendingUsers();
    loadAllUsers();
  } else if (id === "accountChanges") {
    try {
      await api("/api/admin/account-change-requests/read", {method: "POST"});
    } catch (error) {
      console.error("Unable to mark account change requests as read.", error);
    }
    await loadAccountChangeRequests();
  } else if (id === "audit") {
    loadAuditHistory();
  } else if (id === "tickets") {
    loadTickets();
  } else if (id === "requirements") {
    loadRequirementManagement();
  } else if (id === "templates") {
    loadProcessTemplates();
  } else if (id === "updates") {
    AdminUpdates.open();
  }
}

const ADMIN_TAB_HASHES = new Set([
  "users",
  "accountChanges",
  "tickets",
  "audit",
  "requirements",
  "templates",
  "updates",
]);

async function openAdminTabFromHash() {
  const tabId = String(location.hash || "").replace(/^#/, "");
  if (!ADMIN_TAB_HASHES.has(tabId)) return false;
  const button = document.querySelector(`.admin-layout > .tabs button[onclick*="'${tabId}'"]`);
  await showTab(tabId, button, false);
  return true;
}

async function loadAccountChangeRequests() {
  try {
    await verifyAdmin();
    const data = await api("/api/admin/account-change-requests", {cache: "no-store"});
    const requests = data.requests || [];
    $("accountChangeSummary").textContent = `${requests.length} request(s) awaiting review`;
    $("accountChangeList").innerHTML = requests.length
      ? requests.map(accountChangeCard).join("")
      : '<div class="empty">No account change requests are waiting for review.</div>';
    await loadAdminWorkQueueCounts();
  } catch (error) {
    $("accountChangeList").innerHTML = `<div class="message">${E(error.message)}</div>`;
  }
}

function accountChangeCard(item) {
  let current = {};
  let requested = {};
  try {
    current = JSON.parse(item.current_profile_json || "{}") || {};
    requested = JSON.parse(item.requested_profile_json || "{}") || {};
  } catch {
    return `<article class="card"><div class="message">Invalid profile data for request ${Number(item.change_request_id)}. Review is blocked.</div></article>`;
  }
  const deletion = item.request_type === "ACCOUNT_DELETION";
  return `<article class="card">
    <div class="grid">
      <div><span class="muted">Requester</span><br><b>${E(item.display_name)} (${E(item.username)})</b></div>
      <div><span class="muted">Role</span><br><b>${E(item.approved_role)}</b></div>
      <div><span class="muted">Request type</span><br><b>${deletion ? "Account deletion" : "Profile update"}</b></div>
      <div><span class="muted">Submitted</span><br><b>${E(formatDateTime(item.requested_at_utc))}</b></div>
    </div>
    ${deletion
      ? '<div class="message">This user requested account deletion. Approval anonymizes the account and disables sign-in.</div>'
      : `<div class="grid">
          <div>
            <h3>Current profile</h3>
            <div><b>Name:</b> ${E(current.display_name)}</div>
            <div><b>Username:</b> ${E(current.username)}</div>
          </div>
          <div>
            <h3>Requested profile</h3>
            <div><b>Name:</b> ${E(requested.display_name)}</div>
            <div><b>Username:</b> ${E(requested.username)}</div>
          </div>
        </div>`}
    <div class="actions">
      <button type="button" onclick="decideAccountChange(${Number(item.change_request_id)},'REJECT')">Reject</button>
      <button class="primary" type="button" onclick="decideAccountChange(${Number(item.change_request_id)},'APPROVE')">Approve</button>
    </div>
  </article>`;
}

async function decideAccountChange(id, decision) {
  const verb = decision === "APPROVE" ? "approve" : "reject";
  if (!confirm(`${verb[0].toUpperCase() + verb.slice(1)} this account change request?`)) return;
  try {
    const note = decision === "REJECT" ? "Account change rejected by Administrator." : "";
    const result = await api(`/api/admin/account-change-requests/${encodeURIComponent(id)}/decision`, {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({decision, note}),
    });
    await loadAccountChangeRequests();
    await loadAllUsers();
    alert(result.message);
  } catch (error) {
    alert(error.message);
  }
}

async function loadPendingUsers() {
  try {
    await verifyAdmin();
    const data = await api("/api/admin/users/pending", {cache: "no-store"});
    const users = data.users || [];
    $("pendingSummary").textContent = `${users.length} account(s) waiting for approval`;
    $("userList").innerHTML = users.length
      ? users.map(userCard).join("")
      : '<div class="empty">No accounts are waiting for approval.</div>';
    await loadAdminWorkQueueCounts();
  } catch (error) {
    $("userList").innerHTML = `<div class="message">${E(error.message)}</div>`;
  }
}

function accountRole(user) {
  return String(user?.approved_role || user?.requested_role || "N/A").toUpperCase();
}

function renderAllUsers() {
  const selectedRole = String($("accountRoleFilter")?.value || "ALL").toUpperCase();
  const filtered = selectedRole === "ALL"
    ? allAccounts
    : allAccounts.filter(user => accountRole(user) === selectedRole);
  $("accountSummary").textContent = selectedRole === "ALL"
    ? `${allAccounts.length} account(s)`
    : `Showing ${filtered.length} of ${allAccounts.length} account(s)`;
  $("allUserList").innerHTML = filtered.length
    ? filtered.map(accountCard).join("")
    : allAccounts.length
    ? '<div class="empty">No accounts match the selected role.</div>'
    : '<div class="empty">No accounts found.</div>';
}

async function loadAllUsers() {
  try {
    await verifyAdmin();
    const data = await api("/api/admin/users", {cache: "no-store"});
    allAccounts = data.users || [];
    renderAllUsers();
  } catch (error) {
    $("allUserList").innerHTML = `<div class="message">${E(error.message)}</div>`;
  }
}

async function loadAuditHistory() {
  try {
    await verifyAdmin();
    const data = await api("/api/admin/audit-history?limit=200", {cache: "no-store"});
    const events = data.events || [];
    $("auditSummary").textContent = `Showing ${events.length} recent event(s)`;
    $("auditList").innerHTML = events.length
      ? events.map(event => `<article class="card">
          <div class="grid">
            <div><span class="muted">When</span><br><b>${E(formatDateTime(event.created_at_utc))}</b></div>
            <div><span class="muted">Actor</span><br><b>${E(event.actor_name || "System")}</b></div>
            <div><span class="muted">Action</span><br><span class="badge">${E(event.action_code)}</span></div>
            <div><span class="muted">Entity</span><br><b>${E(event.entity_type)} ${E(event.entity_id || "")}</b></div>
          </div>
          ${event.detail_json ? `<details><summary>Details</summary><pre>${E(event.detail_json)}</pre></details>` : ""}
        </article>`).join("")
      : '<div class="empty">No audit events found.</div>';
  } catch (error) {
    $("auditList").innerHTML = `<div class="message">${E(error.message)}</div>`;
  }
}

async function loadTickets() {
  try {
    await verifyAdmin();
    const data = await api("/api/tickets", {cache: "no-store"});
    const tickets = data.tickets || [];
    $("ticketSummary").textContent = `${tickets.length} recent ticket(s)`;
    $("ticketList").innerHTML = tickets.length
      ? tickets.map(ticket => `<article class="card">
          <div class="grid">
            <div><span class="muted">Ticket</span><br><b>${E(ticket.ticket_id)}</b></div>
            <div><span class="muted">Submitted by</span><br><b>${E(ticket.created_by_name)} (${E(ticket.created_by_role)})</b></div>
            <div><span class="muted">Submitted</span><br><b>${E(formatDateTime(ticket.created_at_utc))}</b></div>
            <div><span class="muted">Status</span><br><span class="badge">${E(ticket.status)}</span></div>
          </div>
          <h3>${E(ticket.subject)}</h3>
          <div class="message">${E(ticket.message)}</div>
          ${ticket.attachments?.length
            ? `<div class="ticket-attachments"><b>Attachments</b>${ticket.attachments.map(ticketAttachmentMarkup).join("")}</div>`
            : ""}
          <div class="approval">
            <label>Status
              <select id="ticketStatus-${E(ticket.ticket_id)}">
                <option value="OPEN" ${ticket.status === "OPEN" ? "selected" : ""}>Open</option>
                <option value="IN_PROGRESS" ${ticket.status === "IN_PROGRESS" ? "selected" : ""}>In Progress</option>
                <option value="RESOLVED" ${ticket.status === "RESOLVED" ? "selected" : ""}>Resolved</option>
              </select>
            </label>
            <label>Response to requester
              <textarea id="ticketResponse-${E(ticket.ticket_id)}" rows="3" maxlength="5000">${E(ticket.admin_response || "")}</textarea>
            </label>
          </div>
          <div class="actions">
            <button class="primary" type="button" onclick="updateTicket(${J(ticket.ticket_id)})">Save and Notify Requester</button>
          </div>
        </article>`).join("")
      : '<div class="empty">No request tickets have been submitted.</div>';
    await loadAdminWorkQueueCounts();
  } catch (error) {
    $("ticketList").innerHTML = `<div class="message">${E(error.message)}</div>`;
  }
}

async function updateTicket(id) {
  try {
    await api(`/api/admin/tickets/${encodeURIComponent(id)}/update`, {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({
        status: $(`ticketStatus-${id}`).value,
        adminResponse: $(`ticketResponse-${id}`).value.trim(),
      }),
    });
    await loadTickets();
  } catch (error) {
    alert(error.message);
  }
}

function userCard(user) {
  const id = Number(user.user_id);
  const role = user.requested_role || "OPERATOR";
  return `<article class="card">
    <div class="grid">
      <div><span class="muted">Display Name</span><br><b>${E(user.display_name)}</b></div>
      <div><span class="muted">Username</span><br><b>${E(user.username)}</b></div>
      <div><span class="muted">Requested Role</span><br><span class="badge">${E(role)}</span></div>
    </div>
    <div class="approval">
      <label>Approved Role
        <select id="role-${id}">
          <option value="OPERATOR" ${role === "OPERATOR" ? "selected" : ""}>Operator</option>
          <option value="OWNER" ${role === "OWNER" ? "selected" : ""}>Project Owner</option>
        </select>
      </label>
    </div>
    <div class="actions">
      <button onclick="rejectUser(${id})">Reject</button>
      <button class="primary" onclick="approveUser(${id})">Approve Account</button>
    </div>
  </article>`;
}

function accountCard(user) {
  const id = Number(user.user_id);
  const role = user.approved_role || user.requested_role || "N/A";
  const status = user.account_status || "UNKNOWN";
  const isSelf = id === currentAdminId;
  const canPromote = !isSelf && status === "ACTIVE" && ["OWNER", "OPERATOR"].includes(role);
  const canChangeRole = !isSelf && status === "ACTIVE" && ["OWNER", "OPERATOR"].includes(role);
  const targetRole = role === "OWNER" ? "OPERATOR" : "OWNER";
  const targetRoleLabel = targetRole === "OWNER" ? "Owner" : "Operator";
  const canReset = !isSelf && status === "ACTIVE";
  const canSuspend = !isSelf && status === "ACTIVE";
  const canReactivate = !isSelf && status === "SUSPENDED";
  return `<article class="card account-card">
    <div class="grid">
      <div><span class="muted">Display Name</span><br><b>${E(user.display_name)}</b></div>
      <div><span class="muted">Username</span><br><b>${E(user.username)}</b></div>
      <div><span class="muted">Role / Status</span><br><span class="badge">${E(role)} / ${E(status)}</span></div>
    </div>
    <div class="actions">
      ${canPromote ? `<button type="button" onclick="promoteUserToAdmin(${id},${J(user.username)})">Promote to Admin</button>` : ""}
      ${canChangeRole ? `<button type="button" onclick="changeUserRole(${id},${J(user.username)},${J(targetRole)})">Change to ${targetRoleLabel}</button>` : ""}
      ${canReset ? `<button type="button" onclick="resetUserPassword(${id},${J(user.username)})">Reset Password</button>` : ""}
      ${canSuspend ? `<button type="button" onclick="suspendUserAccount(${id},${J(user.username)})">Suspend</button>` : ""}
      ${canReactivate ? `<button type="button" onclick="reactivateUserAccount(${id},${J(user.username)})">Reactivate</button>` : ""}
      ${isSelf
        ? '<span class="muted">Use My Profile in the application to manage your account.</span>'
        : `<button class="danger" type="button" onclick="deleteUserAccount(${id})">Delete Account</button>`}
    </div>
  </article>`;
}

function showTemporaryPasswordDialog(username, temporaryPassword) {
  const dialog = document.createElement("dialog");
  dialog.className = "admin-password-dialog";
  dialog.setAttribute("aria-labelledby", "adminPasswordDialogTitle");
  const heading = document.createElement("h2");
  heading.id = "adminPasswordDialogTitle";
  heading.textContent = "Temporary password";
  const message = document.createElement("p");
  message.textContent = `Password reset for ${username}. Copy or select this password now; it will only be shown once.`;
  const label = document.createElement("label");
  label.textContent = "Temporary password";
  const input = document.createElement("input");
  input.type = "text";
  input.readOnly = true;
  input.value = temporaryPassword;
  input.setAttribute("aria-label", "Temporary password");
  input.addEventListener("click", () => input.select());
  label.appendChild(input);
  const feedback = document.createElement("p");
  feedback.className = "admin-password-feedback";
  feedback.setAttribute("aria-live", "polite");
  const actions = document.createElement("div");
  actions.className = "actions";
  const copyButton = document.createElement("button");
  copyButton.type = "button";
  copyButton.className = "primary";
  copyButton.textContent = "Copy password";
  copyButton.addEventListener("click", async () => {
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(temporaryPassword);
      } else {
        input.focus();
        input.select();
        if (!document.execCommand("copy")) {
          throw new Error("Copy was blocked. Select the password and copy it manually.");
        }
      }
      feedback.textContent = "Password copied.";
    } catch (error) {
      feedback.textContent = error.message || "Unable to copy. Select the password and copy it manually.";
      input.focus();
      input.select();
    }
  });
  const closeButton = document.createElement("button");
  closeButton.type = "button";
  closeButton.textContent = "Close";
  closeButton.addEventListener("click", () => dialog.close());
  actions.append(copyButton, closeButton);
  dialog.addEventListener("close", () => {
    input.value = "";
    dialog.remove();
  });
  dialog.append(heading, message, label, feedback, actions);
  document.body.appendChild(dialog);
  dialog.showModal();
  input.focus();
  input.select();
}

async function resetUserPassword(id, username) {
  if (!confirm(`Reset the password for ${username}?\n\nTheir current sessions will be signed out. A temporary password will be shown once.`)) {
    return;
  }
  try {
    const result = await api(`/api/admin/users/${encodeURIComponent(id)}/reset-password`, {method: "POST"});
    showTemporaryPasswordDialog(result.username, result.temporaryPassword);
  } catch (error) {
    alert(error.message);
  }
}

async function promoteUserToAdmin(id, username) {
  if (!confirm(`Promote ${username} to Administrator?\n\nThis grants access to account management, request administration, audit history, tickets, and Data Requirement management. Continue only if this access has been approved.`)) {
    return;
  }
  try {
    const result = await api(`/api/admin/users/${encodeURIComponent(id)}/promote-admin`, {method: "POST"});
    alert(result.message || "User promoted to Administrator.");
    await Promise.all([loadPendingUsers(), loadAllUsers()]);
  } catch (error) {
    alert(error.message);
  }
}

async function suspendUserAccount(id, username) {
  if (!confirm(`Suspend ${username}?\n\nTheir active sessions will be signed out immediately and they will not be able to sign in until reactivated.`)) {
    return;
  }
  try {
    const result = await api(`/api/admin/users/${encodeURIComponent(id)}/suspend`, {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({}),
    });
    alert(result.message || "User account suspended.");
    await Promise.all([loadPendingUsers(), loadAllUsers()]);
  } catch (error) {
    alert(error.message);
  }
}

async function reactivateUserAccount(id, username) {
  if (!confirm(`Reactivate ${username}?\n\nThey will be able to sign in again.`)) {
    return;
  }
  try {
    const result = await api(`/api/admin/users/${encodeURIComponent(id)}/reactivate`, {method: "POST"});
    alert(result.message || "User account reactivated.");
    await Promise.all([loadPendingUsers(), loadAllUsers()]);
  } catch (error) {
    alert(error.message);
  }
}

async function changeUserRole(id, username, newRole) {
  const label = newRole === "OWNER" ? "Project Owner" : "Operator";
  if (!confirm(`Change ${username}'s role to ${label}?\n\nTheir active sessions will be signed out.`)) {
    return;
  }
  try {
    const result = await api(`/api/admin/users/${encodeURIComponent(id)}/change-role`, {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({role: newRole}),
    });
    alert(result.message || "User role changed.");
    await Promise.all([loadPendingUsers(), loadAllUsers()]);
  } catch (error) {
    alert(error.message);
  }
}

async function deleteUserAccount(id) {
  if (!confirm("Delete this account?\n\nPersonal account details will be anonymized and sign-in disabled. Request and audit history will be retained. This cannot be undone.")) {
    return;
  }
  try {
    await api(`/api/admin/users/${encodeURIComponent(id)}/delete`, {method: "POST"});
    await Promise.all([loadPendingUsers(), loadAllUsers()]);
  } catch (error) {
    alert(error.message);
  }
}

async function approveUser(id) {
  try {
    await api(`/api/admin/users/${encodeURIComponent(id)}/approve`, {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({approvedRole: $(`role-${id}`).value, note: ""}),
    });
    await Promise.all([loadPendingUsers(), loadAllUsers()]);
  } catch (error) {
    alert(error.message);
  }
}

async function rejectUser(id) {
  try {
    await api(`/api/admin/users/${encodeURIComponent(id)}/reject`, {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({note: "Account rejected by Administrator."}),
    });
    await Promise.all([loadPendingUsers(), loadAllUsers()]);
  } catch (error) {
    alert(error.message);
  }
}

function formatFileSize(bytes) {
  const n = Number(bytes || 0);
  if (n < 1024) return `${n} B`;
  if (n < 1024 ** 2) return `${(n / 1024).toFixed(1)} KB`;
  if (n < 1024 ** 3) return `${(n / 1024 ** 2).toFixed(1)} MB`;
  return `${(n / 1024 ** 3).toFixed(1)} GB`;
}

function formatDateTime(value) {
  if (!value) return "";
  const d = new Date(value);
  return Number.isNaN(d.getTime()) ? String(value) : d.toLocaleString();
}

function showRequirementMessage(message, type = "success") {
  const el = $("requirementManagementMessage");
  el.textContent = message;
  el.className = `requirement-upload-result ${type}`;
}

function clearRequirementMessage() {
  const el = $("requirementManagementMessage");
  el.textContent = "";
  el.className = "hide";
}

let cachedCatalogProducts = [];
let templateProcessRequest = 0;

function activeCatalogProducts(products = cachedCatalogProducts) {
  return (Array.isArray(products) ? products : [])
    .filter(item => String(item?.status || "").toUpperCase() === "ACTIVE" && String(item?.productCode || "").trim())
    .sort((a, b) => String(a.productCode).localeCompare(String(b.productCode), undefined, {sensitivity: "base"}));
}

function catalogPackages(activeProducts) {
  const packages = new Map();
  for (const item of activeProducts) {
    const code = String(item.packageCode || "").trim();
    if (!code) continue;
    const key = code.toLowerCase();
    if (!packages.has(key)) {
      packages.set(key, {
        packageCode: code,
        packageName: String(item.packageName || code).trim() || code,
      });
    }
  }
  return [...packages.values()].sort((a, b) =>
    a.packageCode.localeCompare(b.packageCode, undefined, {sensitivity: "base"})
  );
}

function formatPackageOptionLabel(pkg) {
  return pkg.packageName && pkg.packageName !== pkg.packageCode
    ? `${pkg.packageName} (${pkg.packageCode})`
    : pkg.packageCode;
}

function formatProductOptionLabel(item) {
  const name = String(item.productName || "").trim();
  return name && name !== item.productCode
    ? `${name} (${item.productCode})`
    : item.productCode;
}

function fillProductsForPackage(productSelect, activeProducts, packageCode, preferredProduct = "") {
  if (!productSelect) return "";
  const selectedPackage = String(packageCode || "").trim().toLowerCase();
  const matches = selectedPackage
    ? activeProducts.filter(item => String(item.packageCode || "").trim().toLowerCase() === selectedPackage)
    : [];
  if (!matches.length) {
    productSelect.innerHTML = '<option value="">Select a Product</option>';
    productSelect.value = "";
    productSelect.disabled = true;
    return "";
  }
  productSelect.innerHTML = '<option value="">Select a Product</option>' + matches
    .map(item => `<option value="${E(item.productCode)}">${E(formatProductOptionLabel(item))}</option>`)
    .join("");
  productSelect.disabled = false;
  const restored = matches.some(item => String(item.productCode) === String(preferredProduct));
  productSelect.value = restored ? String(preferredProduct) : "";
  return productSelect.value;
}

function syncCascadePackageAndProduct(packageSelect, productSelect, activeProducts) {
  if (!packageSelect || !productSelect) return "";
  const prevPackage = String(packageSelect.value || "").trim();
  const prevProduct = String(productSelect.value || "").trim();
  if (!activeProducts.length) {
    packageSelect.innerHTML = '<option value="">Upload Product Library first</option>';
    packageSelect.value = "";
    packageSelect.disabled = true;
    productSelect.innerHTML = '<option value="">Select a Product</option>';
    productSelect.value = "";
    productSelect.disabled = true;
    return "";
  }
  const packages = catalogPackages(activeProducts);
  if (!packages.length) {
    // Catalog rows missing PackageCode cannot cascade by package, so expose all active products directly.
    packageSelect.innerHTML = '<option value="">All Products</option>';
    packageSelect.value = "";
    packageSelect.disabled = true;
    productSelect.innerHTML = '<option value="">Select a Product</option>' + activeProducts
      .map(item => `<option value="${E(item.productCode)}">${E(formatProductOptionLabel(item))}</option>`)
      .join("");
    productSelect.disabled = false;
    const restored = activeProducts.some(item => String(item.productCode) === prevProduct);
    productSelect.value = restored ? prevProduct : "";
    return productSelect.value;
  }
  packageSelect.innerHTML = '<option value="">Select a Package</option>' + packages
    .map(pkg => `<option value="${E(pkg.packageCode)}">${E(formatPackageOptionLabel(pkg))}</option>`)
    .join("");
  packageSelect.disabled = false;
  const restoredPackage = packages.some(pkg => pkg.packageCode === prevPackage);
  packageSelect.value = restoredPackage ? prevPackage : "";
  return fillProductsForPackage(productSelect, activeProducts, packageSelect.value, prevProduct);
}

function resetTemplateProcessSelect(placeholder = "Select a Process") {
  templateProcessRequest += 1;
  const processSelect = $("templateProcessCode");
  if (!processSelect) return;
  processSelect.innerHTML = `<option value="">${E(placeholder)}</option>`;
  processSelect.value = "";
  processSelect.disabled = true;
}

function handleRequirementPackageChange(packageCode) {
  fillProductsForPackage($("requirementProductCode"), activeCatalogProducts(), packageCode);
}

function handleTemplatePackageChange(packageCode) {
  fillProductsForPackage($("templateProductCode"), activeCatalogProducts(), packageCode);
  resetTemplateProcessSelect();
}

async function handleTemplateProductChange(productCode, preferredProcess = "") {
  const processSelect = $("templateProcessCode");
  const code = String(productCode || "").trim();
  const requestId = ++templateProcessRequest;
  if (!processSelect) return;
  if (!code) {
    processSelect.innerHTML = '<option value="">Select a Process</option>';
    processSelect.value = "";
    processSelect.disabled = true;
    return;
  }
  processSelect.innerHTML = '<option value="">Loading Processes...</option>';
  processSelect.value = "";
  processSelect.disabled = true;
  try {
    const data = await api(
      `/api/requirement?q=${encodeURIComponent(code)}&productCode=${encodeURIComponent(code)}`,
      {cache: "no-store"}
    );
    if (requestId !== templateProcessRequest || $("templateProcessCode") !== processSelect) return;
    const processes = Array.isArray(data?.processes) ? data.processes : [];
    if (!processes.length) {
      processSelect.innerHTML = '<option value="">No active processes for this Product</option>';
      processSelect.value = "";
      processSelect.disabled = true;
      return;
    }
    const normalized = processes.map((proc, index) => {
      const procCode = String(proc.ProcessCode || "").trim();
      const procName = String(proc.ProcessName || procCode).trim() || procCode;
      const label = procName !== procCode
        ? `${index + 1}. ${procName} (${procCode})`
        : `${index + 1}. ${procCode}`;
      return {procCode, label};
    }).filter(proc => proc.procCode);
    if (!normalized.length) {
      processSelect.innerHTML = '<option value="">No active processes for this Product</option>';
      processSelect.value = "";
      processSelect.disabled = true;
      return;
    }
    processSelect.innerHTML = '<option value="">Select a Process</option>' + normalized
      .map(proc => `<option value="${E(proc.procCode)}">${E(proc.label)}</option>`)
      .join("");
    processSelect.disabled = false;
    const restored = normalized.some(proc => proc.procCode === String(preferredProcess));
    processSelect.value = restored ? String(preferredProcess) : "";
  } catch (error) {
    if (requestId !== templateProcessRequest || $("templateProcessCode") !== processSelect) return;
    processSelect.innerHTML = '<option value="">Upload Data Requirement workbook for this Product first</option>';
    processSelect.value = "";
    processSelect.disabled = true;
  }
}

async function syncAdminCatalogSelectors(products = cachedCatalogProducts) {
  cachedCatalogProducts = Array.isArray(products) ? products : [];
  const active = activeCatalogProducts(cachedCatalogProducts);
  syncCascadePackageAndProduct($("requirementPackageCode"), $("requirementProductCode"), active);
  const prevProcess = $("templateProcessCode")?.value || "";
  const restoredProduct = syncCascadePackageAndProduct($("templatePackageCode"), $("templateProductCode"), active);
  if (restoredProduct) {
    await handleTemplateProductChange(restoredProduct, prevProcess);
  } else {
    resetTemplateProcessSelect();
  }
}

function renderProductLibrary(data) {
  const file = data.file;
  const products = data.products || [];
  const fileBox = $("productLibraryFile");
  const list = $("productLibraryProducts");
  if (file) {
    fileBox.innerHTML = `<div class="requirement-file-card">
      <div class="requirement-file-grid">
        <div class="requirement-file-field"><span>File Name</span><b>${E(file.originalFileName || file.fileName || "")}</b></div>
        <div class="requirement-file-field"><span>Size</span><b>${formatFileSize(file.fileSize)}</b></div>
        <div class="requirement-file-field"><span>Uploaded</span><b>${E(file.uploadedBy || "")}</b></div>
      </div>
      <div class="actions"><button type="button" onclick="downloadProductLibrary()">Download</button></div>
    </div>`;
  } else {
    fileBox.innerHTML = '<div class="system-message">Upload Product_Library.xlsx before uploading product Data Requirement files.</div>';
  }
  void syncAdminCatalogSelectors(products);
  list.innerHTML = products.length
    ? `<p class="muted">${products.length} product(s) recognized.</p><div>${products.map(item => `<span class="badge">${E(item.productCode)} - ${E(item.productName)}</span> `).join("")}</div>`
    : '<div class="empty">No products recognized yet.</div>';
}

function downloadProductLibrary() {
  location.href = "/api/admin/product-library/download";
}

async function loadProductLibrary() {
  try {
    const data = await api("/api/admin/product-library", {cache: "no-store"});
    renderProductLibrary(data);
  } catch (error) {
    $("productLibraryFile").innerHTML = `<div class="system-message">${E(error.message)}</div>`;
    $("productLibraryProducts").innerHTML = "";
  }
}

async function uploadProductLibrary() {
  const input = $("productLibraryExcelFile");
  const button = $("uploadProductLibraryButton");
  const file = input?.files?.[0];
  if (!file) {
    alert("Please choose Product_Library.xlsx.");
    return;
  }
  if (!file.name.toLowerCase().endsWith(".xlsx")) {
    alert("Only .xlsx files are supported.");
    input.value = "";
    return;
  }
  if (!confirm("Upload and validate this Product Library?")) return;
  const form = new FormData();
  form.append("file", file);
  button.disabled = true;
  button.textContent = "Validating...";
  clearRequirementMessage();
  try {
    const result = await api("/api/admin/product-library/upload", {method: "POST", body: form});
    showRequirementMessage(
      `${result.message || "Product Library uploaded."} Recognized products: ${result.productLibrary?.productCount || 0}.`,
      "success"
    );
    input.value = "";
    await loadProductLibrary();
  } catch (error) {
    showRequirementMessage(error.message, "error");
  } finally {
    button.disabled = false;
    button.textContent = "Upload";
  }
}

const ADMIN_SCROLL_LIST_MAX_VISIBLE = 5;
const ADMIN_ACTIVE_REQ_MAX_VISIBLE = 3;
let cachedActiveRequirements = [];
let cachedRequirementArchives = [];
let cachedProcessTemplates = [];

function matchesSearchTokens(values, query) {
  const tokens = String(query || "").trim().toLowerCase().split(/\s+/).filter(Boolean);
  if (!tokens.length) return true;
  const haystack = values.filter(Boolean).join(" ").toLowerCase();
  return tokens.every(token => haystack.includes(token));
}

function filterActiveRequirements(files, query) {
  return (Array.isArray(files) ? files : []).filter(file => matchesSearchTokens([
    file.productCode,
    file.originalFileName,
    file.systemFileName,
    file.fileName,
    file.uploadedBy,
    file.activatedAtUtc,
    file.lastModifiedUtc,
    formatDateTime(file.activatedAtUtc || file.lastModifiedUtc || ""),
  ], query));
}

function filterRequirementArchives(files, query) {
  return (Array.isArray(files) ? files : []).filter(file => matchesSearchTokens([
    file.productCode || "Legacy",
    file.originalFileName,
    file.systemFileName,
    file.fileName,
    file.uploadedBy,
    file.archivedAtUtc,
    file.lastModifiedUtc,
    formatDateTime(file.archivedAtUtc || file.lastModifiedUtc || ""),
  ], query));
}

function filterProcessTemplates(templates, query) {
  return (Array.isArray(templates) ? templates : []).filter(item => matchesSearchTokens([
    item.productCode,
    item.processCode,
    item.fileName,
    item.originalFileName,
    item.uploadedBy,
    ...(item.sheets || []).map(sheet => sheet?.name),
  ], query));
}

function updateScrollListHeight(container, maxVisible = ADMIN_SCROLL_LIST_MAX_VISIBLE) {
  if (!container) return;
  const items = [...(container.children || [])].filter(child =>
    !child.classList?.contains("empty")
    && !child.classList?.contains("system-message")
    && !child.classList?.contains("message")
  );
  const scrollable = items.length > maxVisible;
  container.classList?.toggle?.("is-scrollable", scrollable);
  if (!scrollable) {
    if (container.style) container.style.maxHeight = "";
    return;
  }
  const firstRect = items[0]?.getBoundingClientRect?.();
  const lastRect = items[maxVisible - 1]?.getBoundingClientRect?.();
  const span = firstRect && lastRect ? Math.ceil(lastRect.bottom - firstRect.top) : 0;
  if (span > 0) {
    let verticalChrome = 4;
    if (typeof getComputedStyle === "function") {
      const cs = getComputedStyle(container);
      verticalChrome = Math.ceil(
        (parseFloat(cs.paddingTop) || 0)
        + (parseFloat(cs.paddingBottom) || 0)
        + (parseFloat(cs.borderTopWidth) || 0)
        + (parseFloat(cs.borderBottomWidth) || 0)
      );
    }
    if (container.style) container.style.maxHeight = `${span + verticalChrome}px`;
  } else if (container.style) {
    container.style.maxHeight = "";
  }
}

function renderActiveRequirementFile(files) {
  cachedActiveRequirements = Array.isArray(files) ? files : [];
  applyActiveRequirementFilter(false);
}

function applyActiveRequirementFilter(resetScroll = false) {
  const c = $("activeRequirementFile");
  const summary = $("activeRequirementSummary");
  if (!c) return;
  const query = $("activeRequirementSearch")?.value || "";
  const filtered = filterActiveRequirements(cachedActiveRequirements, query);
  if (summary) {
    summary.textContent = query.trim()
      ? `Showing ${filtered.length} of ${cachedActiveRequirements.length} active library(ies)`
      : `${cachedActiveRequirements.length} active library(ies)`;
  }
  if (!cachedActiveRequirements.length) {
    c.innerHTML = '<div class="system-message">No product Data Requirement workbooks are available.</div>';
  } else if (!filtered.length) {
    c.innerHTML = '<div class="empty">No active Data Requirement workbooks match your search.</div>';
  } else {
    c.innerHTML = filtered.map(file => {
      const product = file.productCode || "";
      const original = file.originalFileName || file.fileName || "";
      const system = file.systemFileName || file.fileName || "";
      const activated = file.activatedAtUtc || file.lastModifiedUtc || "";
      const uploaded = file.uploadedBy || "Legacy / Unknown";
      return `<div class="requirement-file-card requirement-active-card">
        <div class="requirement-file-grid requirement-active-grid">
          <div class="requirement-file-field"><span>Product Code</span><b>${E(product)}</b></div>
          <div class="requirement-file-field"><span>Original File Name</span><b>${E(original)}</b></div>
          <div class="requirement-file-field"><span>System File Name</span><b>${E(system)}</b></div>
          <div class="requirement-file-field"><span>File Size</span><b>${formatFileSize(file.fileSize)}</b></div>
          <div class="requirement-file-field"><span>Activated</span><b>${E(formatDateTime(activated))}</b></div>
          <div class="requirement-file-field"><span>Uploaded By</span><b>${E(uploaded)}</b></div>
          <div class="requirement-active-actions">
            <button type="button" onclick="downloadActiveRequirement(${J(product)})">Download</button>
            <button class="danger" type="button" onclick="deleteActiveRequirement(${J(product)},this)">Delete</button>
          </div>
        </div>
      </div>`;
    }).join("");
  }
  if (resetScroll) c.scrollTop = 0;
  updateScrollListHeight(c, ADMIN_ACTIVE_REQ_MAX_VISIBLE);
}

function renderRequirementArchives(files) {
  cachedRequirementArchives = Array.isArray(files) ? files : [];
  applyRequirementArchiveFilter(false);
}

function applyRequirementArchiveFilter(resetScroll = false) {
  const c = $("requirementArchiveList");
  const summary = $("requirementArchiveSummary");
  if (!c) return;
  const query = $("requirementArchiveSearch")?.value || "";
  const filtered = filterRequirementArchives(cachedRequirementArchives, query);
  if (summary) {
    summary.textContent = query.trim()
      ? `Showing ${filtered.length} of ${cachedRequirementArchives.length} archived version(s)`
      : `${cachedRequirementArchives.length} archived version(s)`;
  }
  if (!cachedRequirementArchives.length) {
    c.innerHTML = '<div class="empty">No archived workbook versions.</div>';
  } else if (!filtered.length) {
    c.innerHTML = '<div class="empty">No archived workbook versions match your search.</div>';
  } else {
    c.innerHTML = filtered.map((file, index) => `<div class="requirement-archive-card">
      <div class="requirement-archive-grid">
        <div class="requirement-file-field"><span>Product Code</span><b>${E(file.productCode || "Legacy")}</b></div>
        <div class="requirement-file-field"><span>Original File Name</span><b>${E(file.originalFileName || file.fileName || "")}</b></div>
        <div class="requirement-file-field"><span>Archive File Name</span><b>${E(file.systemFileName || file.fileName || "")}</b></div>
        <div class="requirement-file-field"><span>Size</span><b>${formatFileSize(file.fileSize)}</b></div>
        <div class="requirement-file-field"><span>Archived</span><b>${E(formatDateTime(file.archivedAtUtc || file.lastModifiedUtc || ""))}</b></div>
        <div><button class="archive-download" data-index="${index}">Download</button></div>
      </div>
    </div>`).join("");
    c.querySelectorAll(".archive-download").forEach(button => button.addEventListener("click", () => {
      const file = filtered[Number(button.dataset.index)];
      downloadArchivedRequirement(file?.fileName, file?.productCode);
    }));
  }
  if (resetScroll) c.scrollTop = 0;
  updateScrollListHeight(c);
}

function downloadActiveRequirement(product) {
  location.href = "/api/admin/requirements/active/download?productCode=" + encodeURIComponent(product || "");
}

async function deleteActiveRequirement(product, button = null) {
  if (!product) {
    alert("Product code is missing.");
    return;
  }
  if (!confirm(`Delete the active Data Requirement workbook for ${product}?\n\nA backup copy will be saved in Archived Versions.`)) {
    return;
  }
  const originalText = button?.textContent;
  if (button) {
    button.disabled = true;
    button.textContent = "Deleting...";
  }
  clearRequirementMessage();
  try {
    const result = await api("/api/admin/requirements/active?productCode=" + encodeURIComponent(product), {method: "DELETE"});
    cachedActiveRequirements = cachedActiveRequirements.filter(item => String(item.productCode || "") !== String(product));
    applyActiveRequirementFilter(false);
    showRequirementMessage(result.message || `Deleted active workbook for ${product}.`, "success");
    await loadRequirementManagement(true);
  } catch (error) {
    showRequirementMessage(error.message, "error");
    alert(error.message);
  } finally {
    if (button && button.isConnected !== false) {
      button.disabled = false;
      if (originalText) button.textContent = originalText;
    }
  }
}

function downloadArchivedRequirement(name, product) {
  if (!name) {
    alert("The archive filename is missing.");
    return;
  }
  location.href = "/api/admin/requirements/archive/" + encodeURIComponent(name) + "/download?productCode=" + encodeURIComponent(product || "");
}

async function loadRequirementManagement(preserve = false) {
  if (!preserve) clearRequirementMessage();
  const active = $("activeRequirementFile");
  const activeSummary = $("activeRequirementSummary");
  const archive = $("requirementArchiveList");
  const summary = $("requirementArchiveSummary");
  cachedActiveRequirements = [];
  cachedRequirementArchives = [];
  active.innerHTML = '<div class="empty">Loading product libraries...</div>';
  if (activeSummary) activeSummary.textContent = "Loading product libraries...";
  archive.innerHTML = '<div class="empty">Loading archived workbooks...</div>';
  summary.textContent = "Loading archive...";
  updateScrollListHeight(active, ADMIN_ACTIVE_REQ_MAX_VISIBLE);
  updateScrollListHeight(archive);
  try {
    await verifyAdmin();
    const result = await api("/api/admin/requirements/status", {cache: "no-store"});
    renderActiveRequirementFile(result.productFiles || []);
    renderRequirementArchives(result.archivedFiles || []);
    await loadProductLibrary();
  } catch (error) {
    cachedActiveRequirements = [];
    cachedRequirementArchives = [];
    active.innerHTML = `<div class="system-message">${E(error.message)}</div>`;
    if (activeSummary) activeSummary.textContent = "Unable to load product libraries.";
    archive.innerHTML = '<div class="system-message">Unable to load archived versions.</div>';
    summary.textContent = "Unable to load archive.";
    updateScrollListHeight(active, ADMIN_ACTIVE_REQ_MAX_VISIBLE);
    updateScrollListHeight(archive);
    console.error(error);
  }
}

async function uploadRequirementExcel() {
  const input = $("requirementExcelFile");
  const product = $("requirementProductCode")?.value.trim();
  const button = $("uploadRequirementButton");
  const file = input?.files?.[0];
  if (!product) {
    alert("Please select a Package and Product.");
    return;
  }
  if (!file) {
    alert("Please choose an Excel workbook.");
    return;
  }
  if (!file.name.toLowerCase().endsWith(".xlsx")) {
    alert("Only .xlsx files are supported.");
    input.value = "";
    return;
  }
  if (file.size > 50 * 1024 * 1024) {
    alert("The selected file exceeds the 50 MB limit.");
    return;
  }
  if (!confirm(`Validate and activate the Data Requirement workbook for product ${product}?`)) {
    return;
  }
  const form = new FormData();
  form.append("file", file);
  form.append("productCode", product);
  button.disabled = true;
  button.textContent = "Validating...";
  clearRequirementMessage();
  try {
    const result = await api("/api/admin/requirements/upload", {method: "POST", body: form});
    const info = result.requirementFile || {};
    const archiveText = info.archivedFileName
      ? `\nArchived previous version: ${info.archivedFileName}`
      : "\nNo previous workbook was archived for this product.";
    const warnings = Number(info.workbook?.warningCount || 0);
    showRequirementMessage(
      (result.message || "Workbook activated successfully.")
      + archiveText
      + (warnings ? `\nValidation warnings: ${warnings}` : ""),
      "success"
    );
    input.value = "";
    await loadRequirementManagement(true);
  } catch (error) {
    showRequirementMessage(error.message, "error");
  } finally {
    button.disabled = false;
    button.textContent = "Validate and Activate";
  }
}

function renderProcessTemplates(templates) {
  cachedProcessTemplates = Array.isArray(templates) ? templates : [];
  applyProcessTemplateFilter(false);
}

function processTemplateApiUrl(product, process, templateId = "") {
  const base = `/api/admin/process-templates/${encodeURIComponent(product || "")}/${encodeURIComponent(process || "")}`;
  const tid = String(templateId || "").trim();
  return tid && tid !== "LEGACY" ? `${base}/${encodeURIComponent(tid)}` : base;
}

function processTemplateDownloadUrl(product, process, templateId = "") {
  const base = `/api/process-templates/${encodeURIComponent(product || "")}/${encodeURIComponent(process || "")}/download`;
  const tid = String(templateId || "").trim();
  return tid && tid !== "LEGACY" ? `${base}?templateId=${encodeURIComponent(tid)}` : base;
}

function applyProcessTemplateFilter(resetScroll = false) {
  const out = $("processTemplateList");
  const summary = $("processTemplateSummary");
  if (!out) return;
  const query = $("processTemplateSearch")?.value || "";
  const filtered = filterProcessTemplates(cachedProcessTemplates, query);
  if (summary) {
    summary.textContent = query.trim()
      ? `Showing ${filtered.length} of ${cachedProcessTemplates.length} template(s)`
      : `${cachedProcessTemplates.length} stored template(s)`;
  }
  if (!cachedProcessTemplates.length) {
    out.innerHTML = '<div class="empty">No process templates uploaded.</div>';
  } else if (!filtered.length) {
    out.innerHTML = '<div class="empty">No process templates match your search.</div>';
  } else {
    out.innerHTML = filtered.map(item => {
      const tid = String(item.templateId || "LEGACY");
      const sum = item.inspection?.summary;
      const summaryLine = sum
        ? `<div class="muted">Meta: ${Number(sum.metadataCount || 0)} · Data tables: ${Number(sum.dataTableCount || 0)} · Formula tables: ${Number(sum.formulaTableCount || 0)} · X:${Number(sum.xColumnCount || 0)} Y:${Number(sum.yColumnCount || 0)}</div>`
        : "";
      return `<article class="card process-template-card">
      <div class="process-template-card-top">
        <div>
          <b>${E(item.productCode)} / ${E(item.processCode)} — ${E(item.templateName || item.fileName)}</b>
          <div class="muted">${E(item.fileName)} · ${E(item.uploadedBy || "")}</div>
          ${summaryLine}
          <div>${(item.sheets || []).map(sheet => `<span class="badge">${E(sheet.name)}</span>`).join(" ")}</div>
        </div>
        <div class="process-template-card-actions">
          <button type="button" onclick="inspectStoredProcessTemplate(${J(item.productCode)}, ${J(item.processCode)}, ${J(tid)})">Inspect / Edit</button>
          <button type="button" onclick="previewStoredProcessTemplate(${J(item.productCode)}, ${J(item.processCode)}, ${J(tid)})">Preview</button>
          <button type="button" onclick="downloadStoredProcessTemplate(${J(item.productCode)}, ${J(item.processCode)}, ${J(tid)})">Download</button>
          <button class="danger" type="button" onclick="deleteStoredProcessTemplate(${J(item.productCode)}, ${J(item.processCode)}, this, ${J(tid)})">Delete</button>
        </div>
      </div>
    </article>`;
    }).join("");
  }
  if (resetScroll) out.scrollTop = 0;
  updateScrollListHeight(out);
}

function inspectStoredProcessTemplate(product, process, templateId = "LEGACY") {
  if (typeof openTemplateInspectionDialog !== "function") return;
  openTemplateInspectionDialog({
    productCode: product,
    processCode: process,
    templateId,
    onSaved: () => loadProcessTemplates(),
  });
}

function previewStoredProcessTemplate(product, process, templateId = "") {
  if (typeof openProcessTemplatePreview !== "function") return;
  openProcessTemplatePreview({
    productCode: product,
    processCode: process,
    templateId,
    downloadUrl: processTemplateDownloadUrl(product, process, templateId),
  });
}

function downloadStoredProcessTemplate(product, process, templateId = "") {
  location.href = processTemplateDownloadUrl(product, process, templateId);
}

async function deleteStoredProcessTemplate(product, process, button = null, templateId = "") {
  if (!product || !process) {
    alert("Product and process codes are required.");
    return;
  }
  if (!confirm(`Delete the uploaded template for ${product} / ${process}?`)) {
    return;
  }
  const message = $("processTemplateMessage");
  const originalText = button?.textContent;
  if (button) {
    button.disabled = true;
    button.textContent = "Deleting...";
  }
  try {
    const result = await api(processTemplateApiUrl(product, process, templateId), {method: "DELETE"});
    cachedProcessTemplates = cachedProcessTemplates.filter(item => !(
      String(item.productCode || "") === String(product)
      && String(item.processCode || "") === String(process)
      && (!templateId || String(item.templateId || "LEGACY") === String(templateId))
    ));
    applyProcessTemplateFilter(false);
    if (message) {
      message.innerHTML = `<div class="message">${E(result.message || "Template deleted.")}</div>`;
    }
    await loadProcessTemplates();
  } catch (error) {
    if (message) {
      message.innerHTML = `<div class="message">${E(error.message)}</div>`;
    }
    alert(error.message);
  } finally {
    if (button && button.isConnected !== false) {
      button.disabled = false;
      if (originalText) button.textContent = originalText;
    }
  }
}

async function loadProcessTemplates() {
  const out = $("processTemplateList");
  const summary = $("processTemplateSummary");
  if (!out) return;
  cachedProcessTemplates = [];
  out.innerHTML = '<div class="empty">Loading templates...</div>';
  if (summary) summary.textContent = "Loading templates...";
  updateScrollListHeight(out);
  try {
    const [data, catalog] = await Promise.all([
      api("/api/admin/process-templates", {cache: "no-store"}),
      api("/api/admin/product-library", {cache: "no-store"}).catch(() => null),
    ]);
    if (catalog) await syncAdminCatalogSelectors(catalog.products || []);
    renderProcessTemplates(data.templates || []);
  } catch (error) {
    cachedProcessTemplates = [];
    out.innerHTML = `<div class="message">${E(error.message)}</div>`;
    if (summary) summary.textContent = "Unable to load templates.";
    updateScrollListHeight(out);
  }
}

async function uploadProcessTemplate() {
  const fileInput = $("processTemplateFile");
  const files = [...(fileInput?.files || [])];
  const product = $("templateProductCode")?.value.trim();
  const process = $("templateProcessCode")?.value.trim();
  const templateName = $("templateDisplayName")?.value.trim() || "";
  const message = $("processTemplateMessage");
  if (!files.length || !product || !process) {
    message.innerHTML = '<div class="message">Product, process and at least one file are required.</div>';
    return;
  }
  const form = new FormData();
  form.append("productCode", product);
  form.append("processCode", process);
  form.append("multi", "1");
  if (templateName) form.append("templateName", templateName);
  files.forEach(file => form.append("files", file));
  try {
    await api("/api/admin/process-templates", {method: "POST", body: form});
    if (fileInput) fileInput.value = "";
    if ($("templateDisplayName")) $("templateDisplayName").value = "";
    message.innerHTML = `<div class="message">${files.length} template(s) uploaded and auto-inspected.</div>`;
    await loadProcessTemplates();
  } catch (error) {
    message.innerHTML = `<div class="message">${E(error.message)}</div>`;
  }
}

async function signOut() {
  try {
    await api("/api/auth/logout", {method: "POST"});
  } finally {
    location.replace("/login");
  }
}

document.addEventListener("DOMContentLoaded", async () => {
  $("accountRoleFilter")?.addEventListener("change", () => renderAllUsers());
  $("activeRequirementSearch")?.addEventListener("input", () => applyActiveRequirementFilter(true));
  $("activeRequirementSearchClear")?.addEventListener("click", () => {
    const input = $("activeRequirementSearch");
    if (input) {
      input.value = "";
      input.focus();
    }
    applyActiveRequirementFilter(true);
  });
  $("requirementArchiveSearch")?.addEventListener("input", () => applyRequirementArchiveFilter(true));
  $("requirementArchiveSearchClear")?.addEventListener("click", () => {
    const input = $("requirementArchiveSearch");
    if (input) {
      input.value = "";
      input.focus();
    }
    applyRequirementArchiveFilter(true);
  });
  $("processTemplateSearch")?.addEventListener("input", () => applyProcessTemplateFilter(true));
  $("processTemplateSearchClear")?.addEventListener("click", () => {
    const input = $("processTemplateSearch");
    if (input) {
      input.value = "";
      input.focus();
    }
    applyProcessTemplateFilter(true);
  });
  window.addEventListener?.("resize", () => {
    updateScrollListHeight($("activeRequirementFile"), ADMIN_ACTIVE_REQ_MAX_VISIBLE);
    updateScrollListHeight($("requirementArchiveList"));
    updateScrollListHeight($("processTemplateList"));
  });
  window.addEventListener?.("hashchange", () => {
    void openAdminTabFromHash();
  });
  try {
    await verifyAdmin();
    await loadAdminWorkQueueCounts();
    window.setInterval(loadAdminWorkQueueCounts, 60000);
    if (!(await openAdminTabFromHash())) {
      await Promise.all([loadPendingUsers(), loadAllUsers()]);
    }
  } catch (error) {
    $("userList").innerHTML = `<div class="message">${E(error.message)}</div>`;
  }
});
