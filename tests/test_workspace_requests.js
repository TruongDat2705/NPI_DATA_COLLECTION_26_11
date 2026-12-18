const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const test = require("node:test");
const openedRequests = [];
let selectedText = "";
const context = {
  E: value => String(value ?? "").replaceAll("&", "&amp;").replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;").replaceAll('"', "&quot;").replaceAll("'", "&#39;"),
  J: value => context.E(JSON.stringify(value ?? "")),
  workflowStatusLabel: value => value,
  formatSubmissionTimestamp: value => new Date(value).toISOString(),
  requestOverdueDays: (due, status) => due === "2000-01-01" && !["APPROVED", "CANCELLED"].includes(status) ? 1 : 0,
  openRequestGroup: (id, target) => openedRequests.push([id, target]),
  window: {getSelection: () => ({toString: () => selectedText})},
};
vm.createContext(context);
vm.runInContext(fs.readFileSync("static/js/workspace-requests.js", "utf8"), context);
const groups = [
  {group_id: "A", group_name: "Alpha", lot_id: "LOT-9", status: "PENDING_REQUEST", created_at: "2026-12-09T08:30:00+00:00", due_date: "2000-01-01", priority: "Low", process_count: 2},
  {group_id: "B", group_name: "Beta", status: "PENDING_REQUEST", pending_review_process_count: 1, priority: "High", product_code: "P2", assigned_operators: "Alex", processes: [{request_id: "CHILD", process_name: "Assembly"}]},
  {group_id: "C", group_name: "<script>", status: "APPROVED", due_date: "2000-01-01", process_count: 1},
  {group_id: "D", status: "CANCELLED", due_date: "2000-01-01"},
];
const ids = filtered => Array.from(filtered, row => row.group_id);
test("KPI counts distinguish terminal, overdue and process-level review states", () => {
  assert.equal(JSON.stringify(context.workspaceCounts(groups)), JSON.stringify({active: 2, review: 1, overdue: 1}));
  const partial = {...groups[1], waiting_for_process_submissions: true};
  assert.equal(context.workspaceCounts([partial]).review, 1);
  assert.match(context.workspaceRequestTable([partial], "", "owner"), /Waiting for remaining processes/);
});
test("search includes lot, operator, product and child ID without losing combined filters", () => {
  for (const [search, expected] of [["lot-9", "A"], ["alex", "B"], ["p2", "B"], ["child", "B"], ["assembly", "B"]]) {
    assert.deepEqual(ids(context.filterWorkspaceRequests(groups, {search})), [expected]);
  }
  assert.deepEqual(ids(context.filterWorkspaceRequests(groups, {search: "alex", product: "missing"})), []);
});
test("sort and KPI filters preserve deterministic scope without mutating API records", () => {
  assert.deepEqual(ids(context.filterWorkspaceRequests(groups, {quick: "review"})), ["B"]);
  assert.deepEqual(ids(context.filterWorkspaceRequests(groups, {quick: "overdue"})), ["A"]);
  assert.deepEqual(ids(context.filterWorkspaceRequests(groups, {quick: "active", sort: "priority"})), ["B", "A"]);
  assert.deepEqual(ids(groups), ["A", "B", "C", "D"]);
});
test("latest due date and lowest priority sort keep missing values last and preserve API order", () => {
  const records = [
    {group_id: "A", due_date: "2026-12-10", priority: "High"},
    {group_id: "B", due_date: "2026-12-20", priority: "Low"},
    {group_id: "C", priority: "Medium"},
    {group_id: "D", due_date: "2026-12-20"},
    {group_id: "E", due_date: null, priority: null},
  ];
  assert.deepEqual(ids(context.filterWorkspaceRequests(records, {sort: "due"})), ["A", "B", "D", "C", "E"]);
  assert.deepEqual(ids(context.filterWorkspaceRequests(records, {sort: "due-latest"})), ["B", "D", "A", "C", "E"]);
  assert.deepEqual(ids(context.filterWorkspaceRequests(records, {sort: "priority"})), ["A", "C", "B", "D", "E"]);
  assert.deepEqual(ids(context.filterWorkspaceRequests(records, {sort: "priority-lowest"})), ["B", "C", "A", "D", "E"]);
  assert.deepEqual(ids(records), ["A", "B", "C", "D", "E"]);
});
test("operator history shows and sorts by priorities of processes assigned to that operator", () => {
  const records = [{
    group_id: "REQ-1",
    priority: "High",
    processes: [
      {priority: "High", assigned_operator_user_ids: [11]},
      {priority: "Medium", assigned_operator_user_ids: [12]},
    ],
  }];
  const operatorHtml = context.workspaceRequestTable(records, "", "operator", false, 12);
  const ownerHtml = context.workspaceRequestTable(records, "", "owner");

  assert.match(operatorHtml, /data-priority="Medium">Medium priority/);
  assert.match(ownerHtml, /data-priority="High">High priority/);
  assert.deepEqual(
    ids(context.filterWorkspaceRequests([
      {...records[0], group_id: "A", priority: "High", processes: [{priority: "Low", assigned_operator_user_ids: [12]}]},
      {...records[0], group_id: "B", priority: "Low", processes: [{priority: "High", assigned_operator_user_ids: [12]}]},
    ], {sort: "priority", role: "operator", userId: 12})),
    ["B", "A"],
  );
});
test("request tables keep status without an approval progress column", () => {
  for (const role of ["admin", "owner", "operator"]) {
    const html = context.workspaceRequestTable(groups, "A", role);
    assert.match(html, /<table class="request-history-table" aria-label="Collection requests">/);
    assert.match(html, /<th scope="col">Create date<\/th><th scope="col">Due date<\/th>/);
    assert.match(html, /&lt;script&gt;/);
    assert.doesNotMatch(html, /<script>|<th scope="col">Approved<\/th>|<progress/);
    assert.match(html, /data-workflow-status="APPROVED"/);
    assert.match(html, /<td class="request-create-date-cell"><time datetime="2026-12-09T08:30:00\+00:00">2026-12-09T08:30:00\.000Z<\/time><\/td>/);
    assert.doesNotMatch(html, /Created:/);
    assert.match(html, /aria-pressed="true"/);
    assert.match(html, /requestHistoryDetail/);
  }
  const ownerHistory = context.workspaceRequestTable([{...groups[0], created_by: "Owner <One>"}], "A", "owner", true);
  assert.match(ownerHistory, /<th scope="col">Owner<\/th>/);
  assert.match(ownerHistory, /<td>Owner &lt;One&gt;<\/td>/);
  assert.doesNotMatch(ownerHistory, /<th scope="col">Approved<\/th>|<progress/);
});
test("production shell wires real wizard and keeps one main landmark with role-protected Admin entry", () => {
  const html = fs.readFileSync("static/index.html", "utf8");
  assert.equal((html.match(/<main\b/g) || []).length, 1);
  assert.match(html, /<main id="workspaceContent"/);
  assert.match(html, /id="workspaceAdminButton" class="hide"/);
  assert.match(html, /combined-request-wizard\.js/);
  assert.ok(html.indexOf("workspace-requests.js") < html.indexOf("dashboard.js"));
  assert.ok(html.indexOf("combined-requests.js") < html.indexOf("combined-request-wizard.js"));
  assert.doesNotMatch(html, /Preview role|Prototype controls/);
});
test("entire request row opens request details without double-triggering buttons or blocking text selection", () => {
  const html = context.workspaceRequestTable(groups, "A", "owner");
  assert.match(html, /<tr class="request-history-tr" onclick="openWorkspaceRequestRow\(event, &quot;A&quot;\)">/);

  openedRequests.length = 0;
  selectedText = "";
  context.openWorkspaceRequestRow({target: {closest: () => null}}, "A");
  assert.deepEqual(openedRequests, [["A", "requestHistoryDetail"]]);

  openedRequests.length = 0;
  context.openWorkspaceRequestRow({target: {closest: sel => (sel.includes("button") ? {} : null)}}, "A");
  assert.deepEqual(openedRequests, []);

  selectedText = "REQ-2026";
  context.openWorkspaceRequestRow({target: {closest: () => null}}, "A");
  assert.deepEqual(openedRequests, []);
  selectedText = "";
});

test("cancel from a file input keeps the request drawer open", () => {
  const handlers = {};
  const drawer = {
    open: true,
    addEventListener(event, handler) { handlers[event] = handler; },
    close() { this.open = false; },
  };
  const drawerContext = {document: {getElementById: () => drawer}};
  vm.createContext(drawerContext);
  vm.runInContext(fs.readFileSync("static/js/workspace-requests.js", "utf8"), drawerContext);
  drawerContext.initializeRequestDrawer(drawer);

  const fileInput = {type: "file"};
  handlers.cancel({target: fileInput, preventDefault: () => assert.fail("File cancel was intercepted")});
  assert.equal(drawer.open, true);

  handlers.cancel({target: drawer, preventDefault() {}});
  assert.equal(drawer.open, false);
});

test("request drawer fills workspace area below top header and right of sidebar non-modally", () => {
  const css = fs.readFileSync("static/css/product-refresh.css", "utf8");
  assert.match(css, /dialog\.request-drawer\{[^}]*top:var\(--request-drawer-top,70px\);right:0;bottom:0;left:var\(--request-drawer-left,208px\);z-index:20;/);
  assert.doesNotMatch(css, /dialog\.request-drawer\{[^}]*inset:0[^}]*width:100vw/);

  const cssVars = {};
  let showCalls = 0;
  let showModalCalls = 0;
  let focused = 0;
  let resizeHandler = null;
  const drawerWithShow = {
    open: false,
    style: {setProperty: (k, v) => { cssVars[k] = v; }},
    show() { showCalls++; this.open = true; },
    showModal() { showModalCalls++; this.open = true; },
    querySelector: () => ({focus: () => { focused++; }}),
  };
  let topRect = {bottom: 72.4};
  let navRect = {right: 210.2, bottom: 700};
  const drawerCtx = {
    window: {
      innerWidth: 1280,
      addEventListener(event, fn) { if (event === "resize") resizeHandler = fn; },
    },
    document: {
      activeElement: null,
      getElementById: id => (id === "requestDrawer" ? activeDrawer : id === "mainNavigation" ? {getBoundingClientRect: () => navRect} : null),
      querySelector: sel => (sel === ".top" ? {getBoundingClientRect: () => topRect} : null),
    },
  };
  let activeDrawer = drawerWithShow;
  vm.createContext(drawerCtx);
  vm.runInContext(fs.readFileSync("static/js/workspace-requests.js", "utf8"), drawerCtx);

  drawerCtx.showRequestDrawer();
  assert.equal(showCalls, 1);
  assert.equal(showModalCalls, 0);
  assert.equal(focused, 1);
  assert.equal(cssVars["--request-drawer-top"], "72px");
  assert.equal(cssVars["--request-drawer-left"], "210px");

  // Verify resize updates bounds while open
  topRect = {bottom: 84};
  navRect = {right: 170, bottom: 700};
  resizeHandler();
  assert.equal(cssVars["--request-drawer-top"], "84px");
  assert.equal(cssVars["--request-drawer-left"], "170px");

  // Verify fallback to showModal when drawer.show is unavailable
  let fallbackModalCalls = 0;
  activeDrawer = {
    open: false,
    showModal() { fallbackModalCalls++; this.open = true; },
  };
  drawerCtx.showRequestDrawer();
  assert.equal(fallbackModalCalls, 1);
});

test("workspaceReplaceRequest filters operator New Assignments by that operator's assigned processes", async () => {
  const mkEl = () => ({
    value: "",
    checked: false,
    innerHTML: "",
    textContent: "",
    isConnected: true,
    addEventListener() {},
    focus() {},
    querySelector: () => null,
  });
  const elements = Object.fromEntries([
    "work", "requestHistoryResults", "requestHistorySummary", "requestHistoryClear",
    "requestHistorySearch", "requestHistoryProduct", "requestHistoryDueFrom",
    "requestHistoryDueTo", "requestHistoryOperator", "requestHistoryOverdueOnly",
    "requestHistoryStatus", "requestHistorySort", "requestDrawer",
  ].map(id => [id, mkEl()]));

  const ctx = {
    E: v => String(v ?? ""),
    J: v => JSON.stringify(v),
    role: "operator",
    currentUser: {userId: 4, role: "OPERATOR"},
    navigationState: {source: null, listStatus: ""},
    requestHistorySelectedId: null,
    requestHistoryFilters: {},
    requestDetailSequence: 0,
    workspaceListSequence: 0,
    closeRequestDrawer() {},
    initializeRequestDrawer() {},
    navOn() {},
    requestOverdueDays: () => 0,
    formatSubmissionTimestamp: v => v || "",
    workflowStatusLabel: v => v,
    fetchJson: async () => [{
      group_id: "GRP-OP",
      group_name: "Split Run",
      status: "PENDING_REQUEST",
      processes: [
        {request_id: "P1", status: "PENDING_REQUEST", assigned_operator_user_ids: [4]},
        {request_id: "P2", status: "PENDING_REQUEST", assigned_operator_user_ids: [5]},
      ],
    }],
    document: {getElementById: id => elements[id] || null},
  };
  vm.createContext(ctx);
  vm.runInContext(fs.readFileSync("static/js/workspace-requests.js", "utf8"), ctx);
  vm.runInContext(fs.readFileSync("static/js/combined-requests.js", "utf8"), ctx);

  await ctx.listRequestGroups("PENDING_REQUEST");
  assert.match(elements.requestHistorySummary.textContent, /Showing 1 of 1/);

  // Submitting P1 removes GRP-OP from Op 4's New Assignments without throwing actorUserId ReferenceError
  vm.runInContext("workspaceReplaceRequest", ctx)({
    group_id: "GRP-OP",
    status: "PENDING_REQUEST",
    waiting_for_process_submissions: true,
    processes: [
      {request_id: "P1", status: "PENDING_REVIEW", assigned_operator_user_ids: [4]},
      {request_id: "P2", status: "PENDING_REQUEST", assigned_operator_user_ids: [5]},
    ],
  });
  assert.match(elements.requestHistorySummary.textContent, /Showing 0 of 0/);
});

test("workspaceRequestTable shows per-process status and due date only when operator has 2+ assigned processes", () => {
  const esc = v => String(v ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
  const ctx = {
    E: esc,
    J: v => JSON.stringify(v),
    requestOverdueDays: (due, status) => (status === "PENDING_REQUEST" && due === "2026-12-10" ? 2 : 0),
    formatSubmissionTimestamp: v => v || "",
    workflowStatusLabel: v => ({
      PENDING_REQUEST: "Pending Request",
      PENDING_REVIEW: "Pending Review",
    }[v] || v),
  };
  vm.createContext(ctx);
  vm.runInContext(fs.readFileSync("static/js/workspace-requests.js", "utf8"), ctx);

  const multiGroup = {
    group_id: "GRP-MULTI-OP",
    group_name: "Wafer Prep",
    status: "PENDING_REQUEST",
    waiting_for_process_submissions: true,
    due_date: "2026-12-20",
    priority: "High",
    assigned_operators: "Op A, Op B",
    processes: [
      {
        request_id: "P1",
        process_name: "Saw <Wash>",
        status: "PENDING_REQUEST",
        priority: "High",
        due_date: "2026-12-10",
        assigned_operator_user_ids: [10],
      },
      {
        request_id: "P2",
        process_name: "OCR Label",
        status: "PENDING_REVIEW",
        priority: "Low",
        due_date: "2026-12-18",
        assigned_operator_user_ids: [10],
      },
      {
        request_id: "P3",
        process_name: "Final AOI",
        status: "PENDING_REQUEST",
        priority: "Medium",
        due_date: "2026-12-25",
        assigned_operator_user_ids: [11],
      },
    ],
  };

  // Operator 10 (assigned 2 of 3 processes) sees per-process status, priority & due date for Saw <Wash> and OCR Label only
  const opHtml = ctx.workspaceRequestTable([multiGroup], null, "operator", false, 10);
  assert.match(opHtml, /operator-process-lines/);
  assert.match(opHtml, /Saw &lt;Wash&gt;/);
  assert.doesNotMatch(opHtml, /Saw <Wash>/);
  assert.match(opHtml, /OCR Label/);
  assert.doesNotMatch(opHtml, /Final AOI/);
  assert.match(opHtml, /Pending Request/);
  assert.match(opHtml, /Pending Review/);
  assert.match(opHtml, /class="operator-process-priority" data-priority="High">High priority<\/small>/);
  assert.match(opHtml, /class="operator-process-priority" data-priority="Low">Low priority<\/small>/);
  assert.doesNotMatch(opHtml, /Medium priority/);
  assert.doesNotMatch(opHtml, /<\/div><small data-priority=/);
  assert.match(opHtml, /2026-12-10/);
  assert.match(opHtml, /Overdue 2d/);
  assert.match(opHtml, /2026-12-18/);
  assert.doesNotMatch(opHtml, /2026-12-25/);

  // Operator 11 (assigned only 1 process) keeps single group-level cells
  const opSingleHtml = ctx.workspaceRequestTable([multiGroup], null, "operator", false, 11);
  assert.doesNotMatch(opSingleHtml, /operator-process-lines/);

  // Owner and Admin keep single group-level cells
  const ownerHtml = ctx.workspaceRequestTable([multiGroup], null, "owner", true, 1);
  assert.doesNotMatch(ownerHtml, /operator-process-lines/);
  assert.match(ownerHtml, /Waiting for remaining processes/);

  const adminHtml = ctx.workspaceRequestTable([multiGroup], null, "admin", false, 1);
  assert.doesNotMatch(adminHtml, /operator-process-lines/);
});

test("request tables display Laserscribe and future process extra fields safely without duplicates", () => {
  const html = context.workspaceRequestTable([
    {
      group_id: "REQ-LS",
      group_name: "Wafer Saw Lot",
      status: "PENDING_REQUEST",
      created_at: "2026-12-10T05:00:00+00:00",
      laserscribe: "LS-01",
      extra_fields: {laserscribe: "LS-01", mold_id: "M-22", empty_one: "   "},
      extra_field_labels: {laserscribe: "Laserscribe", mold_id: "Mold ID"},
    },
    {
      group_id: "REQ-UNLABELLED",
      group_name: "Custom Only",
      status: "PENDING_REQUEST",
      extra_fields: {wafer_notch: "N-9"},
    },
    {
      group_id: "REQ-PLAIN",
      group_name: "Plain",
      status: "PENDING_REQUEST",
    },
    {
      group_id: "REQ-XSS",
      group_name: "XSS",
      status: "PENDING_REQUEST",
      extra_fields: {bad_field: "<img src=x onerror=alert(1)>"},
      extra_field_labels: {bad_field: "<img src=x onerror=alert(1)>"},
    },
  ], null, "owner");

  const lsMatches = html.match(/<small class="request-extra-field">Laserscribe: LS-01<\/small>/g) || [];
  assert.equal(lsMatches.length, 1);
  assert.match(html, /<small class="request-extra-field">Mold ID: M-22<\/small>/);
  assert.doesNotMatch(html, /empty_one/);
  assert.match(html, /<small class="request-extra-field">wafer notch: N-9<\/small>/);
  assert.doesNotMatch(html, /<img\b|<script>/);
  assert.match(html, /&lt;img src=x onerror=alert\(1\)&gt;: &lt;img src=x onerror=alert\(1\)&gt;/);

  const plainHtml = context.workspaceRequestTable([{group_id: "P1", status: "PENDING_REQUEST"}], null, "owner");
  assert.doesNotMatch(plainHtml, /request-extra-field/);
  assert.match(plainHtml, /<td class="request-create-date-cell">-<\/td>/);
});
