function workspaceMatchesQuick(group, filter) {
  if (filter === "active") return !["APPROVED", "CANCELLED"].includes(group.status);
  if (filter === "review") return group.status === "PENDING_REVIEW" || Number(group.pending_review_process_count) > 0;
  if (filter === "overdue") return requestOverdueDays(group.due_date, group.status) > 0;
  return true;
}

function workspaceCounts(groups) {
  return Object.fromEntries(["active", "review", "overdue"].map(filter =>
    [filter, groups.filter(group => workspaceMatchesQuick(group, filter)).length]
  ));
}

function workspaceRolePriority(group, role, userId) {
  if (role !== "operator" || !Array.isArray(group.processes)) return group.priority || "";
  const priorityRank = {High: 0, Medium: 1, Low: 2};
  const assignedPriorities = group.processes
    .filter(process => Array.isArray(process.assigned_operator_user_ids)
      && process.assigned_operator_user_ids.map(Number).includes(Number(userId)))
    .map(process => process.priority)
    .filter(priority => Object.hasOwn(priorityRank, priority))
    .sort((left, right) => priorityRank[left] - priorityRank[right]);
  return assignedPriorities[0] || group.priority || "";
}

function filterWorkspaceRequests(groups, filters = {}) {
  const lower = value => String(value || "").trim().toLowerCase();
  const filtered = groups.filter(group => {
    const searchable = [group.group_id, group.request_id, group.group_name, group.lot_id,
      group.laserscribe, ...Object.values(group.extra_fields || {}),
      group.product_code, group.product_name, group.assigned_operators, group.assigned_operator_name,
      ...(group.processes || []).flatMap(process => [process.request_id, process.process_name])];
    const due = group.due_date || "";
    return (!filters.search || searchable.some(value => lower(value).includes(lower(filters.search))))
      && lower(`${group.product_code || ""} ${group.product_name || ""}`).includes(lower(filters.product))
      && lower(group.assigned_operators || group.assigned_operator_name).includes(lower(filters.operator))
      && (!filters.dueFrom || (due && due >= filters.dueFrom))
      && (!filters.dueTo || (due && due <= filters.dueTo))
      && (!filters.overdueOnly || workspaceMatchesQuick(group, "overdue"))
      && (!filters.status || (filters.status === "PENDING_REVIEW"
        ? workspaceMatchesQuick(group, "review")
        : group.status === filters.status))
      && workspaceMatchesQuick(group, filters.quick);
  });
  const priority = filters.sort === "priority-lowest"
    ? {Low: 0, Medium: 1, High: 2}
    : {High: 0, Medium: 1, Low: 2};
  return filtered.sort((left, right) => {
    let result = 0;
    if (filters.sort === "name") result = String(left.group_name || left.group_id).localeCompare(String(right.group_name || right.group_id));
    else if (["priority", "priority-lowest"].includes(filters.sort)) {
      result = (priority[workspaceRolePriority(left, filters.role, filters.userId)] ?? 3)
        - (priority[workspaceRolePriority(right, filters.role, filters.userId)] ?? 3);
    }
    else if (filters.sort === "due-latest") result = String(right.due_date || "").localeCompare(String(left.due_date || ""));
    else result = String(left.due_date || "9999-12-31").localeCompare(String(right.due_date || "9999-12-31"));
    return result || String(left.group_id).localeCompare(String(right.group_id));
  });
}

function workspaceSummary(groups) {
  const counts = workspaceCounts(groups);
  const labels = {active: "Active requests", review: "Awaiting review", overdue: "Overdue"};
  return `<section class="workspace-stats" aria-label="Visible request summary">${Object.entries(counts).map(([filter, count]) =>
    `<button type="button" class="workspace-stat" data-filter="${filter}"
      onclick="openWorkspaceFilter(${J(filter)})"><span>${labels[filter]}</span><strong>${count}</strong></button>`
  ).join("")}</section>`;
}

function openWorkspaceFilter(filter) {
  requestHistoryFilters[""] = {...requestHistoryFilters[""], quick: filter};
  mainTab("workflow", document.getElementById("workflowTab"), "history");
}

function openWorkspaceRequestRow(event, groupId) {
  if (event?.target?.closest?.("a, button, input, select, textarea, label")) return;
  if (typeof window !== "undefined" && window.getSelection?.().toString()) return;
  openRequestGroup(groupId, "requestHistoryDetail");
}

function workspaceExtraFieldEntries(record) {
  if (!record || typeof record !== "object") return [];
  const entries = [];
  const seen = new Set();
  const labels = record.extra_field_labels && typeof record.extra_field_labels === "object"
    ? record.extra_field_labels
    : {};
  const addEntry = (code, rawValue, fallbackLabel) => {
    const value = String(rawValue ?? "").trim();
    if (!value || seen.has(code)) return;
    seen.add(code);
    const label = String(labels[code] || fallbackLabel || code.replace(/_/g, " ")).trim() || code;
    entries.push([label, value]);
  };
  if (record.laserscribe) addEntry("laserscribe", record.laserscribe, "Laserscribe");
  for (const [code, val] of Object.entries(record.extra_fields || {})) {
    addEntry(code, val, code === "laserscribe" ? "Laserscribe" : code.replace(/_/g, " "));
  }
  return entries;
}

function workspaceRequestTable(groups, selectedId, viewRole, showOwner = false, userId = null) {
  if (!groups.length) return '<div class="empty" role="status">No requests match these filters.</div>';
  return `<div class="request-history-table-wrap" tabindex="0" aria-label="Scrollable request table"><table class="request-history-table" aria-label="Collection requests">
    <thead><tr><th scope="col">Request / product</th><th scope="col">Status</th><th scope="col">Create date</th><th scope="col">Due date</th>
      ${showOwner ? '<th scope="col">Owner</th>' : ""}<th scope="col">Operators${viewRole === "admin" ? " / Owner" : ""}</th></tr></thead>
    <tbody>${groups.map(group => {
      const overdue = requestOverdueDays(group.due_date, group.status);
      const overdueNames = Array.isArray(group.processes)
        ? group.processes
            .filter(p => requestOverdueDays(p?.due_date, p?.status) > 0)
            .map(p => p.process_name || p.process_code)
            .filter(Boolean)
        : [];
      const overdueText = overdueNames.length
        ? `Overdue ${overdue}d · ${overdueNames.join(", ")}`
        : `Overdue ${overdue}d`;
      const priority = workspaceRolePriority(group, viewRole, userId);
      const myAssignedProcesses = viewRole === "operator" && userId != null && Array.isArray(group.processes)
        ? group.processes.filter(p =>
            Array.isArray(p?.assigned_operator_user_ids)
            && p.assigned_operator_user_ids.some(uid => uid != null && String(uid) === String(userId))
          )
        : [];
      const showPerProcessOperatorCells = viewRole === "operator" && myAssignedProcesses.length >= 2;
      const statusCellMarkup = showPerProcessOperatorCells
        ? `<div class="operator-process-lines">${myAssignedProcesses.map(p => {
            const pName = p.process_name || p.process_code || p.request_id || "Process";
            const pStatus = p.status || group.status;
            const pPriority = p.priority || group.priority || "";
            return `<div class="operator-process-line"><span class="operator-process-name">${E(pName)}</span><span class="tag" data-workflow-status="${E(pStatus)}">${E(workflowStatusLabel(pStatus))}</span><small class="operator-process-priority" data-priority="${E(pPriority)}">${E(pPriority || "No")} priority</small></div>`;
          }).join("")}</div>`
        : `<span class="tag" data-workflow-status="${E(group.waiting_for_process_submissions ? "WAITING_FOR_PROCESSES" : group.status)}">${E(group.waiting_for_process_submissions
          ? "Waiting for remaining processes"
          : workflowStatusLabel(group.status))}</span><small data-priority="${E(priority)}">${E(priority || "No")} priority</small>`;
      const dueCellMarkup = showPerProcessOperatorCells
        ? `<div class="operator-process-lines">${myAssignedProcesses.map(p => {
            const pName = p.process_name || p.process_code || p.request_id || "Process";
            const pStatus = p.status || group.status;
            const pDue = p.due_date || group.due_date || "";
            const pOverdue = requestOverdueDays(pDue, pStatus);
            return `<div class="operator-process-line"><span class="operator-process-name">${E(pName)}:</span> <span>${E(pDue || "No due date")}</span>${pOverdue > 0 ? `<small class="dashboard-overdue">Overdue ${pOverdue}d</small>` : ""}</div>`;
          }).join("")}</div>`
        : `${E(group.due_date || "No due date")}${overdue > 0 ? `<small class="dashboard-overdue">${E(overdueText)}</small>` : ""}`;
      const extraFieldsMarkup = workspaceExtraFieldEntries(group)
        .map(([label, value]) => `<small class="request-extra-field">${E(label)}: ${E(value)}</small>`)
        .join("");
      const createDateCellMarkup = group.created_at
        ? `<time datetime="${E(group.created_at)}">${E(formatSubmissionTimestamp(group.created_at))}</time>`
        : "-";
      return `<tr class="request-history-tr" onclick="openWorkspaceRequestRow(event, ${J(group.group_id)})"><td><button type="button" class="request-history-row" data-group-id="${E(group.group_id)}"
        aria-pressed="${String(selectedId) === String(group.group_id)}"
        onclick="openRequestGroup(${J(group.group_id)}, 'requestHistoryDetail')">
        <strong>${E(group.group_name || group.group_id)}</strong><small>${E(group.group_id)}</small></button>
        <small>${E(group.product_name || group.product_code || "-")} · Lot ${E(group.lot_id || "-")}</small>
        ${extraFieldsMarkup}</td>
        <td>${statusCellMarkup}</td>
        <td class="request-create-date-cell">${createDateCellMarkup}</td>
        <td>${dueCellMarkup}</td>
        ${showOwner ? `<td>${E(group.created_by || "-")}</td>` : ""}
        <td>${E(group.assigned_operators || group.assigned_operator_name || "-")}${viewRole === "admin" ? `<small>Owner ${E(group.created_by || "-")}</small>` : ""}</td></tr>`;
    }).join("")}</tbody></table></div>`;
}

let requestDrawerOpener = null;
let requestDrawerResizeBound = false;
let requestDetailSequence = 0;
let workspaceListSequence = 0;
let workspaceDashboardSequence = 0;
let workspaceReplaceRequest = null;
function syncRequestDrawerBounds(drawer) {
  if (!drawer || !drawer.style?.setProperty || typeof document === "undefined") return;
  const topBar = document.querySelector?.(".top");
  const nav = document.getElementById?.("mainNavigation");
  const isMobile = typeof window !== "undefined" && Number(window.innerWidth) > 0 && window.innerWidth <= 767;
  const top = isMobile
    ? (nav?.getBoundingClientRect
        ? Math.max(0, Math.round(nav.getBoundingClientRect().bottom))
        : (topBar?.getBoundingClientRect ? Math.max(0, Math.round(topBar.getBoundingClientRect().bottom)) : 0))
    : (topBar?.getBoundingClientRect ? Math.max(0, Math.round(topBar.getBoundingClientRect().bottom)) : 70);
  const left = isMobile
    ? 0
    : (nav?.getBoundingClientRect ? Math.max(0, Math.round(nav.getBoundingClientRect().right)) : 208);
  drawer.style.setProperty("--request-drawer-top", `${top}px`);
  drawer.style.setProperty("--request-drawer-left", `${left}px`);
}
function bindRequestDrawerResize() {
  if (requestDrawerResizeBound || typeof window === "undefined" || typeof window.addEventListener !== "function") return;
  requestDrawerResizeBound = true;
  window.addEventListener("resize", () => {
    const drawer = typeof document !== "undefined" ? document.getElementById?.("requestDrawer") : null;
    if (drawer?.open) syncRequestDrawerBounds(drawer);
  });
}
function showRequestDrawer() {
  const drawer = document.getElementById("requestDrawer");
  if (!drawer || drawer.open) return;
  requestDrawerOpener = document.activeElement;
  bindRequestDrawerResize();
  syncRequestDrawerBounds(drawer);
  if (typeof drawer.show === "function") drawer.show();
  else drawer.showModal();
  drawer.querySelector?.("button")?.focus?.();
}
function closeRequestDrawer() {
  const drawer = document.getElementById("requestDrawer");
  if (drawer?.open) {
    requestDetailSequence++;
    drawer.close();
  }
}
function initializeRequestDrawer(drawer) {
  drawer.addEventListener("keydown", event => {
    if (event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      closeRequestDrawer();
    }
  });
  drawer.addEventListener("close", () => {
    if (document.getElementById("requestDrawer")?.open) return;
    const selected = [...document.querySelectorAll(".request-history-row")]
      .find(button => button.dataset.groupId === String(requestHistorySelectedId));
    const target = requestDrawerOpener?.isConnected ? requestDrawerOpener : selected;
    target?.focus();
  });
  drawer.addEventListener("cancel", event => {
    if (event.target !== drawer) return;
    event.preventDefault();
    closeRequestDrawer();
  });
}
