function rolePie(title, values) {
  const entries = Object.entries(values || {}).filter(([, value]) => Number(value) > 0);
  const priorityOrder = ["High", "Medium", "Low"];
  if (entries.every(([label]) => priorityOrder.includes(label))) {
    entries.sort(([left], [right]) => priorityOrder.indexOf(left) - priorityOrder.indexOf(right));
  }
  const total = entries.reduce((sum, [, value]) => sum + Number(value), 0);
  const colors = ["#176b87", "#b7791f", "#166534", "#b42318", "#6750a4"];
  const priorityColors = {High: "#EE0000", Medium: "#ffff00", Low: "#008000"};
  const colorFor = (label, index) => priorityColors[label] || colors[index % colors.length];
  let start = -Math.PI / 2;
  const slices = entries.map(([label, value], index) => {
    const end = start + Number(value) / total * Math.PI * 2;
    const x1 = 100 + 84 * Math.cos(start), y1 = 100 + 84 * Math.sin(start);
    const x2 = 100 + 84 * Math.cos(end), y2 = 100 + 84 * Math.sin(end);
    const large = end - start > Math.PI ? 1 : 0;
    const path = entries.length === 1 ? "M100 16 A84 84 0 1 1 99.99 16 Z" : `M100 100 L${x1} ${y1} A84 84 0 ${large} 1 ${x2} ${y2} Z`;
    start = end;
    return `<path d="${path}" fill="${colorFor(label, index)}"></path>`;
  }).join("");
  const legend = entries.map(([label, value], index) => `<div><span style="display:inline-block;width:10px;height:10px;border-radius:50%;background:${colorFor(label, index)};margin-right:7px"></span>${E(label.replaceAll("_"," "))}: <span class="dashboard-count-shape"><strong>${Number(value)}</strong></span></div>`).join("");
  return `<section class="card"><h3>${E(title)}</h3>${total ? `<div class="dashboard-chart-content"><svg viewBox="0 0 200 200" role="img" aria-label="${E(title)}: ${total} total"><title>${E(title)}: ${total} total</title>${slices}<circle class="dashboard-chart-total-shape" cx="100" cy="100" r="31"/><text class="dashboard-chart-total" x="100" y="101">${total}</text><text class="dashboard-chart-total-label" x="100" y="116">total</text></svg><div class="dashboard-chart-legend">${legend}</div></div>` : '<div class="empty">No data</div>'}</section>`;
}

function dashboardQuickActions() {
  const definitions = {
    ADMIN: {
      title: "Manage the request queue",
      actions: [
        ["requests", "Open request history"],
        ["users", "Admin Console"],
        ["export-report", "Export request report"],
      ],
    },
    OWNER: {
      title: "Coordinate data collection",
      actions: [
        ["create", "Create a request"],
        ["review", "Review submissions"],
        ["history", "Request history"],
      ],
    },
    OPERATOR: {
      title: "Complete assigned data collection",
      actions: [
        ["pending", "Start assigned work"],
        ["rejected", "Update returned work"],
        ["history", "My request history"],
      ],
    },
  };
  const view = definitions[currentUser?.role];
  if (!view) return "";
  return `
    <section class="dashboard-welcome ${currentUser.role === "ADMIN" ? "dashboard-welcome-admin" : ""}" aria-labelledby="dashboardWelcomeTitle">
      <div>
        <p class="dashboard-eyebrow">${E(formatRole(currentUser.role))} workspace</p>
        <h2 id="dashboardWelcomeTitle">${E(view.title)}</h2>
      </div>
      <div class="dashboard-quick-actions">
        ${view.actions.map(([action, title], index) => `
          <button type="button" class="dashboard-action ${index === 0 ? "dashboard-action-primary" : "dashboard-action-secondary"}" onclick="openDashboardAction(${J(action)})">
            <b>${E(title)}</b>
          </button>
        `).join("")}
      </div>
    </section>
  `;
}

function dashboardRequestsByPriority(requestsByPriority) {
  const order = ["High", "Medium", "Low"];
  const priorities = order
    .filter(priority => Array.isArray(requestsByPriority?.[priority]))
    .map(priority => [priority, requestsByPriority[priority]]);
  if (!priorities.length) {
    return '<section class="card"><h3>Requests by Priority</h3><div class="empty">No requests found.</div></section>';
  }
  return `
    <section class="card dashboard-requests-by-priority">
      <h3>Requests by Priority</h3>
      ${priorities.map(([priority, requests]) => {
        const panelId = `dashboard-priority-${priority.replaceAll(/[^a-zA-Z0-9_-]/g, "-")}`;
        return `
          <section class="request-card">
            <button type="button" class="dashboard-status-toggle"
              aria-expanded="false"
              aria-controls="${E(panelId)}"
              onclick="toggleDashboardRequestStatus(${J(panelId)}, this)">
              <span>${E(priority)}</span>
              <b class="dashboard-count-shape"><strong>${requests.length}</strong><span>requests</span></b>
            </button>
            <div id="${E(panelId)}" class="dashboard-status-requests hide">
              ${requests.map(item => `
                <button type="button" class="dashboard-request-link"
                  onclick="dashboardOpenRequest(${J(item.groupId)})">
                  <span><strong>${E(item.name || item.requestId)}</strong><small>${E(item.groupId)}</small></span>
                  <span>${E(item.productName || item.productCode)} · ${Number(item.processCount)} process(es) · Completed: ${E(item.completedDate || "-")}</span>
                </button>
              `).join("")}
            </div>
          </section>
        `;
      }).join("")}
    </section>
  `;
}

function overdueDaysCount(dueDate, status = "") {
  if (["APPROVED", "CANCELLED"].includes(String(status || "").toUpperCase())) {
    return 0;
  }
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(dueDate || "").trim());
  if (!match) return 0;
  const due = Date.UTC(Number(match[1]), Number(match[2]) - 1, Number(match[3]));
  const now = new Date();
  const today = Date.UTC(now.getFullYear(), now.getMonth(), now.getDate());
  return due < today ? Math.floor((today - due) / 86400000) : 0;
}

function dashboardActionQueue(actionQueue) {
  const actionable = actionQueue?.items || [];
  const totalCount = Number(actionQueue?.total || 0);
  const now = new Date();
  const today = [
    now.getFullYear(),
    String(now.getMonth() + 1).padStart(2, "0"),
    String(now.getDate()).padStart(2, "0"),
  ].join("-");
  const rows = [...actionable].sort((left, right) => {
    const leftOverdue = left.due_date && left.due_date < today;
    const rightOverdue = right.due_date && right.due_date < today;
    if (leftOverdue !== rightOverdue) return leftOverdue ? -1 : 1;
    if (left.due_date && right.due_date && left.due_date !== right.due_date) {
      return left.due_date.localeCompare(right.due_date);
    }
    if (left.due_date && !right.due_date) return -1;
    if (!left.due_date && right.due_date) return 1;
    const priority = {High: 0, Medium: 1, Low: 2};
    return (priority[left.priority] ?? 3) - (priority[right.priority] ?? 3);
  });
  if (!rows.length) {
    return '<section class="card dashboard-action-queue"><h3>Needs your attention</h3><div class="empty">No requests need action right now.</div></section>';
  }
  return `
    <section class="card dashboard-action-queue">
      <div class="dashboard-section-heading">
        <h3>Needs your attention</h3>
        <span>${totalCount} request(s)</span>
      </div>
      <div class="dashboard-action-items">
        ${rows.map(item => {
          const overdueDays = overdueDaysCount(item.due_date, item.status);
          const overdue = overdueDays > 0;
          return `
            <button type="button" class="dashboard-action-item"
              onclick="dashboardOpenRequest(${J(item.group_id)}, ${J(item.status)})">
              <span class="dashboard-action-item-main">
                <strong>${E(item.request_name || item.group_id)}</strong>
                <small>${E(item.group_id)} · ${E(item.product_name || item.product_code)} · Lot ${E(item.lot_id || "-")}</small>
              </span>
              <span class="dashboard-action-item-meta">
                <span class="tag ${overdue ? "dashboard-overdue" : ""}">${Number(item.process_count) > 1 ? `${Number(item.process_count)} processes need action` : E(workflowStatusLabel(item.status))}</span>
                <small>${overdue ? `Overdue · ${E(item.due_date)} (${overdueDays}d)` : `Due: ${E(item.due_date || "No due date")}`}</small>
              </span>
            </button>
          `;
        }).join("")}
      </div>
    </section>
  `;
}

function toggleDashboardRequestStatus(panelId, button) {
  const panel = document.getElementById(panelId);
  if (!panel) return;
  const expanded = button.getAttribute("aria-expanded") === "true";
  panel.classList.toggle("hide", expanded);
  button.setAttribute("aria-expanded", String(!expanded));
}

function dashboardOpenRequest(groupId, status) {
  dashboardRequestSelection = {groupId, status};
  const action = role === "owner"
    ? "review"
    : role === "operator" && status === "PENDING_REQUEST"
      ? "pending"
      : role === "operator" && status === "REJECTED"
        ? "rejected"
        : "history";
  mainTab("workflow", document.getElementById("workflowTab"), action);
}

function openDashboardAction(action) {
  if (action === "users") {
    window.location.href = "/admin";
    return;
  }
  if (action === "export-report") {
    window.location.href = "/api/admin/reports/requests.csv";
    return;
  }
  mainTab("workflow", document.getElementById("workflowTab"), action);
}

async function loadRoleDashboard() {
  const output = document.getElementById("roleDashboard");
  if (!output || !currentUser) return;
  output.innerHTML = '<div class="empty">Loading dashboard...</div>';
  try {
    if (currentUser.role === "ADMIN") {
      const data = await fetchJson("/api/admin/dashboard", {cache: "no-store"});
      output.innerHTML = `${dashboardActionQueue(data.actionItems)}${dashboardQuickActions()}<div class="grid">${rolePie("Account Roles", data.roles)}${rolePie("Ticket Status", data.tickets)}</div>`;
      return;
    }
    if (currentUser.role === "OPERATOR") {
      await loadOperatorDashboard();
      return;
    }
    const data = await fetchJson("/api/owner/dashboard", {cache: "no-store"});
    output.innerHTML = `${dashboardActionQueue(data.actionItems)}${dashboardQuickActions()}<div class="dashboard-split">${rolePie("Workload by Priority — All Products", data.priorityCounts)}${dashboardRequestsByPriority(data.requestsByPriority)}</div>`;
  } catch (error) {
    output.innerHTML = `<div class="system-message">${E(error.message)}</div>`;
  }
}

async function loadOperatorDashboard() {
  const output = document.getElementById("roleDashboard");
  if (!output) return;
  try {
    const data = await fetchJson("/api/operator/dashboard", {cache: "no-store"});
    output.innerHTML = `${dashboardActionQueue(data.actionItems)}${dashboardQuickActions()}<div class="dashboard-split">${rolePie("Workload by Priority — All Products", data.priorityCounts)}${dashboardRequestsByPriority(data.requestsByPriority)}</div>`;
  } catch (error) {
    output.innerHTML = `<div class="system-message">${E(error.message)}</div>`;
  }
}


function renderRoleNav(initialAction = "") {
  const roleNav = document.getElementById(
    "roleNav"
  );

  const work = document.getElementById(
    "work"
  );
  const dashboardSelection = dashboardRequestSelection;
  dashboardRequestSelection = null;

  if (!currentUser) {
    work.innerHTML = `
      <div class="empty">
        Loading user...
      </div>
    `;

    return;
  }

  navigationState = {
    source: null,
    listStatus: "",
    requestId: null,
    productCode: "",
  };
  if (role === "admin") {
    roleNav.innerHTML = `<button class="on" data-view="request-list" data-status="" data-count-for="TOTAL" onclick="listRequestGroups('',this,true)">Request History <span class="count-badge" hidden>0</span></button>`;
    refreshWorkflowTabCounts();
    listRequestGroups(
      "",
      roleNav.firstElementChild,
      false,
      dashboardSelection?.groupId
    );
    return;
  }

  if (role === "owner") {
    roleNav.innerHTML = `
      <button
        class="on"
        data-view="owner-create"
        onclick="ownerCreate(this)"
      >
        Create Request
      </button>

      <button
        data-view="request-list"
        data-status="PENDING_REVIEW"
        data-count-for="PENDING_REVIEW"
        onclick="
          listRequestGroups(
            'PENDING_REVIEW',
            this,
            true
          )
        "
      >
        Awaiting Review <span class="count-badge" hidden>0</span>
      </button>

      <button
        data-view="request-list"
        data-status=""
        data-count-for="TOTAL"
        onclick="
          listRequestGroups(
            '',
            this,
            true
          )
        "
      >
        Request History <span class="count-badge" hidden>0</span>
      </button>

    `;

    refreshWorkflowTabCounts();
    if (dashboardSelection || initialAction === "review" || initialAction === "history") {
      const status = dashboardSelection
        ? dashboardSelection.status === "PENDING_REVIEW"
          ? "PENDING_REVIEW"
          : ""
        : initialAction === "review"
          ? "PENDING_REVIEW"
          : "";
      listRequestGroups(
        status,
        findRequestListButton(status),
        false,
        dashboardSelection?.groupId
      );
    } else {
      ownerCreate(roleNav.firstElementChild);
    }
  } else {
    roleNav.innerHTML = `
      <button
        class="on"
        data-view="request-list"
        data-status="PENDING_REQUEST"
        data-count-for="PENDING_REQUEST"
        onclick="
          listRequestGroups(
            'PENDING_REQUEST',
            this,
            true
          )
        "
      >
        New Assignments <span class="count-badge" hidden>0</span>
      </button>

      <button
        data-view="request-list"
        data-status="PENDING_REVIEW"
        data-count-for="PENDING_REVIEW"
        onclick="
          listRequestGroups(
            'PENDING_REVIEW',
            this,
            true
          )
        "
      >
        Submitted to Owner <span class="count-badge" hidden>0</span>
      </button>

      <button
        data-view="request-list"
        data-status="REJECTED"
        data-count-for="REJECTED"
        onclick="
          listRequestGroups(
            'REJECTED',
            this,
            true
          )
        "
      >
        Returned for Changes <span class="count-badge" hidden>0</span>
      </button>

      <button
        data-view="request-list"
        data-status=""
        data-count-for="TOTAL"
        onclick="
          listRequestGroups(
            '',
            this,
            true
          )
        "
      >
        Request History <span class="count-badge" hidden>0</span>
      </button>

    `;

    refreshWorkflowTabCounts();
    const status = dashboardSelection
      ? ["PENDING_REQUEST", "REJECTED"].includes(dashboardSelection.status)
        ? dashboardSelection.status
        : ""
      : initialAction === "history"
        ? ""
        : initialAction === "rejected"
          ? "REJECTED"
          : "PENDING_REQUEST";
    listRequestGroups(
      status,
      findRequestListButton(status),
      false,
      dashboardSelection?.groupId
    );
  }

}


function navOn(button, dismissBadge = false) {
  document
    .querySelectorAll(
      "#roleNav button"
    )
    .forEach(item => {
      item.classList.remove("on");
      item.removeAttribute("aria-current");
    });

  button?.classList.add("on");
  button?.setAttribute("aria-current", "page");
  const badge = button?.querySelector(".count-badge");
  const countKey = button?.dataset.countFor;
  if (dismissBadge && badge && countKey) {
    badge.hidden = true;
    fetchJson(
      `/api/request-tabs/${encodeURIComponent(countKey)}/read`,
      {method: "POST"},
    ).then(refreshWorkflowTabCounts).catch(error => {
      console.error("Unable to mark request tab as read.", error);
    });
  }
}


function findRequestListButton(status) {
  return [
    ...document.querySelectorAll(
      "#roleNav button"
    ),
  ].find(button => (
    button.dataset.view
      === "request-list"
    && button.dataset.status
      === (status ?? "")
  ));
}


function findOwnerCreateButton() {
  return document.querySelector(
    '#roleNav button[data-view="owner-create"]'
  );
}


async function fetchJson(
  url,
  options = {}
) {
  const response = await fetch(
    url,
    {
      credentials: "same-origin",
      ...options,
    }
  );

  if (response.status === 401) {
    window.location.replace("/login");

    throw new Error(
      "Authentication required."
    );
  }

  let result = {};

  try {
    result = await response.json();
  } catch {
    result = {};
  }

  if (!response.ok) {
    throw new Error(
      result.message
      || `Request failed (${response.status}).`
    );
  }

  return result;
}
