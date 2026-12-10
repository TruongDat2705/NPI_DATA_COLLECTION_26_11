const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

const context = {
  E(value) {
    return String(value ?? "").replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;").replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;").replaceAll("'", "&#39;");
  },
  J(value) {
    return JSON.stringify(value);
  },
  currentUser: {role: "OWNER"},
  role: "owner",
  formatRole(role) {
    return role === "OWNER" ? "Project Owner" : role;
  },
  workflowStatusLabel(status) {
    return status.replaceAll("_", " ");
  },
  requestOverdueDays() { return 0; },
};
vm.createContext(context);
vm.runInContext(fs.readFileSync("static/js/workspace-requests.js", "utf8"), context);
vm.runInContext(fs.readFileSync("static/js/dashboard.js", "utf8"), context);

const ownerActions = context.dashboardQuickActions();
assert.equal((ownerActions.match(/dashboard-action-primary/g) || []).length, 1);
assert.equal((ownerActions.match(/dashboard-action-secondary/g) || []).length, 2);
assert.doesNotMatch(ownerActions, /Create and assign requests|Choose the data and assign an Operator/);

context.currentUser = {role: "ADMIN"};
const adminActions = context.dashboardQuickActions();
assert.match(adminActions, /dashboard-welcome-admin/);
assert.doesNotMatch(adminActions, /Review active work queues first, then use history and setup tools when needed\./);
assert.match(adminActions, /Manage the request queue/);

const pie = context.roleBreakdown("Workload by Priority — All Products", {
  Low: 2,
  Medium: 3,
  High: 3,
});
assert.match(pie, /Workload by Priority — All Products/);
assert.match(pie, /8 total/);
assert.match(pie, /aria-label="Medium: 3 of 8"/);
assert.match(pie, /aria-label="Low: 2 of 8"/);
assert.match(pie, /aria-label="High: 3 of 8"/);
assert.doesNotMatch(pie, /<svg/);
assert.ok(
  pie.indexOf('High:') < pie.indexOf('Medium:') && pie.indexOf('Medium:') < pie.indexOf('Low:'),
  "Priority bars should remain High, Medium, Low",
);
assert.doesNotMatch(pie, /Urgent/);

const priorityRequests = context.dashboardRequestsByPriority({
  Urgent: [{
    groupId: "REQ-1",
    requestId: "REQ-1",
    name: "Assembly",
    productName: "Product",
    processCount: 1,
    completedDate: "2026-12-01",
  }],
  High: [{
    groupId: "REQ-3",
    requestId: "REQ-3",
    name: "High priority request",
    productName: "Product",
    processCount: 1,
    completedDate: "2026-12-03",
  }],
  Medium: [],
  Low: [{
    groupId: "GRP-2",
    requestId: "GRP-2",
    name: "Combined request",
    productName: "Product",
    processCount: 2,
    completedDate: "2026-12-02",
  }],
});
assert.match(priorityRequests, /Requests by Priority/);
assert.doesNotMatch(priorityRequests, /Urgent|Assembly|REQ-1/);
assert.match(priorityRequests, /High priority request/);
assert.match(priorityRequests, /REQ-3/);
assert.match(priorityRequests, /Completed: 2026-12-03/);
assert.match(priorityRequests, /Medium/);
assert.match(priorityRequests, /Low/);
assert.match(priorityRequests, /Combined request/);
assert.match(priorityRequests, /Completed: 2026-12-02/);
assert.match(priorityRequests, /dashboardOpenRequest\("GRP-2"\)/);
assert.doesNotMatch(priorityRequests, /PENDING REQUEST|REJECTED/);

context.currentUser = {role: "OWNER"};
const actionQueue = context.dashboardActionQueue({
  total: 2,
  items: [
  {
    request_id: "REQ-LATE",
    group_id: "GRP-LATE",
    request_name: "Late request",
    process_count: 2,
    product_name: "Product",
    lot_id: "LOT-1",
    due_date: "2000-01-01",
    priority: "Low",
    status: "PENDING_REVIEW",
  },
  {
    request_id: "REQ-NO-DATE",
    group_id: "REQ-NO-DATE",
    process_name: "No due date",
    product_code: "P2",
    status: "PENDING_REVIEW",
  },
  ],
});
assert.ok(
  actionQueue.indexOf("REQ-LATE") < actionQueue.indexOf("REQ-NO-DATE"),
  "Overdue work should be listed before requests with no due date",
);
assert.match(actionQueue, /Overdue · 2000-01-01/);
assert.match(actionQueue, /Late request/);
assert.match(actionQueue, /2 processes need action/);
assert.doesNotMatch(actionQueue, /Late process/);
assert.match(actionQueue, /dashboardOpenRequest\("GRP-LATE", "PENDING_REVIEW"\)/);
assert.match(context.dashboardActionQueue({items: [], total: 0}), /No requests need action right now/);
const manyTasks = context.dashboardActionQueue({
  items: Array.from({length: 9}, (_, index) => ({
    request_id: `REQ-${index}`,
    group_id: `REQ-${index}`,
    status: "PENDING_REVIEW",
  })),
  total: 9,
});
assert.match(manyTasks, /9 request\(s\)/);
assert.equal((manyTasks.match(/class="dashboard-action-item"/g) || []).length, 6);
assert.match(manyTasks, /Open request list · 9 needing attention/);
const allTasks = context.dashboardActionQueue({
  items: Array.from({length: 25}, (_, index) => ({
    request_id: `REQ-${index}`,
    group_id: `REQ-${index}`,
    status: "PENDING_REVIEW",
  })),
  total: 25,
});
assert.equal((allTasks.match(/class="dashboard-action-item"/g) || []).length, 6);
assert.match(allTasks, /Open request list · 25 needing attention/);

(async () => {
  const dashboardOutput = {innerHTML: "", isConnected: true};
  context.document = {
    getElementById(id) {
      return id === "roleDashboard" ? dashboardOutput : null;
    },
  };
  context.fetchJson = async url => url === "/api/request-groups" ? [{status: "APPROVED"}] : ({
    actionItems: {total: 0, items: []},
    roles: {},
    tickets: {},
    priorityCounts: {},
    requestsByPriority: {High: [], Medium: [], Low: []},
  });
  context.roleBreakdown = () => "<section>Workload</section>";
  context.dashboardRequestsByPriority = () => "<section>Priority list</section>";

  for (const role of ["OWNER", "OPERATOR"]) {
    context.currentUser = {role};
    context.role = role.toLowerCase();
    await context.loadRoleDashboard();
    assert.equal((dashboardOutput.innerHTML.match(/class="workspace-stat"/g) || []).length, 3);
    assert.doesNotMatch(dashboardOutput.innerHTML, /data-filter="approved"/);
    assert.ok(
      dashboardOutput.innerHTML.indexOf("dashboard-welcome") >= 0
        && dashboardOutput.innerHTML.indexOf("dashboard-welcome")
        < dashboardOutput.innerHTML.indexOf("Needs your attention"),
      `${role} sees the primary action and summary before attention queue`,
    );
  }
  context.currentUser = {role: "ADMIN"};
  context.role = "admin";
  await context.loadRoleDashboard();
  assert.equal((dashboardOutput.innerHTML.match(/class="workspace-stat"/g) || []).length, 3);
  assert.doesNotMatch(dashboardOutput.innerHTML, /data-filter="approved"/);
  assert.doesNotMatch(dashboardOutput.innerHTML, /Needs your attention/);
  assert.match(dashboardOutput.innerHTML, /Manage the request queue/);
  let rejectOldDashboard;
  let dashboardCalls = 0;
  context.fetchJson = async url => {
    if (url === "/api/request-groups") return [];
    if (++dashboardCalls === 1) return new Promise((_, reject) => { rejectOldDashboard = reject; });
    return {actionItems: {total: 0, items: []}, priorityCounts: {}, requestsByPriority: {}};
  };
  const oldDashboard = context.loadRoleDashboard();
  await context.loadRoleDashboard();
  rejectOldDashboard(new Error("Stale failure"));
  await oldDashboard;
  assert.doesNotMatch(dashboardOutput.innerHTML, /Stale failure/);
  assert.match(dashboardOutput.innerHTML, /Visible request summary/);

  let openedFullscreen = false;
  const requestLoads = [];
  context.role = "operator";
  context.currentUser = {role: "OPERATOR"};
  context.dashboardRequestSelection = null;
  context.document.getElementById = id => id === "workflowTab"
    ? {id}
    : id === "roleNav"
      ? {innerHTML: "", firstElementChild: {}}
      : id === "work"
        ? {innerHTML: ""}
        : null;
  context.refreshWorkflowTabCounts = () => {};
  context.findRequestListButton = status => ({status});
  context.listRequestGroups = (...args) => requestLoads.push(args);
  context.openRequestGroup = () => { openedFullscreen = true; };
  context.mainTab = (section, button, action) => {
    assert.equal(section, "workflow");
    context.renderRoleNav(action);
  };
  const operatorQueue = context.dashboardActionQueue({
    total: 1,
    items: [{group_id: "GRP-1", status: "PENDING_REQUEST"}],
  });
  const action = operatorQueue.match(/class="workspace-queue-more" onclick="openDashboardAction\("([^"]+)"\)"/)[1];
  context.openDashboardAction(action);
  assert.equal(requestLoads.pop()[0], "PENDING_REQUEST");

  context.dashboardOpenRequest("GRP-1", "PENDING_REQUEST");
  assert.equal(openedFullscreen, false);
  assert.equal(requestLoads[0][0], "PENDING_REQUEST");
  assert.equal(requestLoads[0][3], "GRP-1");

  for (const [userRole, viewRole, status, expectedListStatus] of [
    ["OWNER", "owner", "PENDING_REVIEW", "PENDING_REVIEW"],
    ["OPERATOR", "operator", "REJECTED", "REJECTED"],
    ["ADMIN", "admin", "PENDING_REQUEST", ""],
  ]) {
    context.role = viewRole;
    context.currentUser = {role: userRole};
    context.dashboardOpenRequest("GRP-2", status);
    const [listStatus, , , selectedGroupId] = requestLoads.at(-1);
    assert.equal(listStatus, expectedListStatus);
    assert.equal(selectedGroupId, "GRP-2");
  }

  console.log("Dashboard uses compact summaries, bounded attention queue and role-specific navigation.");
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
