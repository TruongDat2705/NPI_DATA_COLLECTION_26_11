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
  formatRole(role) {
    return role === "OWNER" ? "Project Owner" : role;
  },
  workflowStatusLabel(status) {
    return status.replaceAll("_", " ");
  },
};
vm.createContext(context);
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

const pie = context.rolePie("Workload by Priority — All Products", {
  Low: 2,
  Medium: 3,
  High: 3,
});
assert.match(pie, /Workload by Priority — All Products/);
assert.match(pie, /class="dashboard-chart-total"[^>]*>8<\/text>/);
assert.match(pie, /Medium: <span class="dashboard-count-shape"><strong>3<\/strong>/);
assert.match(pie, /Low: <span class="dashboard-count-shape"><strong>2<\/strong>/);
assert.match(pie, /background:#EE0000[^"]*"><\/span>High:/);
assert.match(pie, /background:#ffff00[^"]*"><\/span>Medium:/);
assert.match(pie, /background:#008000[^"]*"><\/span>Low:/);
assert.ok(
  pie.indexOf('fill="#EE0000"') < pie.indexOf('fill="#ffff00"')
    && pie.indexOf('fill="#ffff00"') < pie.indexOf('fill="#008000"'),
  "Priority slices should progress High, Medium, Low clockwise",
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
assert.match(manyTasks, /REQ-8/);
assert.doesNotMatch(manyTasks, /Open request list/);
const allTasks = context.dashboardActionQueue({
  items: Array.from({length: 25}, (_, index) => ({
    request_id: `REQ-${index}`,
    group_id: `REQ-${index}`,
    status: "PENDING_REVIEW",
  })),
  total: 25,
});
assert.match(allTasks, /REQ-24/);
assert.doesNotMatch(allTasks, /Open request list/);

(async () => {
  const dashboardOutput = {innerHTML: ""};
  context.document = {
    getElementById(id) {
      return id === "roleDashboard" ? dashboardOutput : null;
    },
  };
  context.fetchJson = async () => ({
    actionItems: {total: 0, items: []},
    roles: {},
    tickets: {},
    priorityCounts: {},
    requestsByPriority: {High: [], Medium: [], Low: []},
  });
  context.rolePie = () => "<section>Workload</section>";
  context.dashboardRequestsByPriority = () => "<section>Priority list</section>";

  for (const role of ["ADMIN", "OWNER", "OPERATOR"]) {
    context.currentUser = {role};
    await context.loadRoleDashboard();
    assert.ok(
      dashboardOutput.innerHTML.indexOf("Needs your attention")
        < dashboardOutput.innerHTML.indexOf("workspace"),
      `${role} sees the action queue before quick actions`,
    );
  }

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

  console.log("Dashboard puts the request action queue first for every role.");
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
