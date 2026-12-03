const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

const listeners = {};
const documentListeners = {};
const panel = {hidden: true};
const button = {
  attributes: {},
  addEventListener(name, callback) { listeners[name] = callback; },
  setAttribute(name, value) { this.attributes[name] = value; },
  focus() { this.focused = true; },
};
const widget = {
  contains(target) { return target === button || target === inside; },
};
const inside = {};
const outside = {};
const openedGroups = [];
const openedRequests = [];
const openedTickets = [];
let profileOpened = 0;
const notificationList = {innerHTML: ""};
const notificationResponse = {
  unreadCount: 1,
  notifications: [{
    notification_id: 1,
    notification_type: "COMBINED_REQUEST_READY",
    request_id: "REQ-CHILD-1",
    request_group_id: "GRP-1",
    ticket_id: null,
    title: "Combined request ready",
    message: "Two processes are ready for review.",
    is_read: 0,
    created_at_utc: "2026-10-22T10:00:00",
  }],
};
const profileDialog = {
  open: false,
  showModal() { this.open = true; profileOpened++; },
};
const requestTicketDialog = {
  open: false,
  showModal() { this.open = true; openedTickets.push("dialog-opened"); },
};
const elements = {
  notificationButton: button,
  notificationWidget: widget,
  notificationPanel: panel,
  notificationList,
  profileDialog,
  requestTicketDialog,
  myTicketList: {innerHTML: ""},
};
const context = {
  console,
  role: "owner",
  currentUser: {role: "OWNER"},
  window: {
    location: {href: ""},
    sessionStorage: {getItem() { return null; }, setItem() {}},
  },
  alert(msg) { throw new Error(`Unexpected alert: ${msg}`); },
  document: {
    addEventListener(name, callback) { documentListeners[name] = callback; },
    getElementById(id) { return elements[id] || null; },
    querySelector() { return null; },
    querySelectorAll() { return []; },
  },
  async fetchJson(url) {
    if (url === "/api/notifications") return notificationResponse;
    if (url === "/api/tickets") return {tickets: []};
    return {};
  },
  escapeHtml(value) { return String(value ?? ""); },
  mainTab() {},
  async openRequestGroup(groupId) { openedGroups.push(groupId); },
  async openRequest(requestId) { openedRequests.push(requestId); },
};

vm.createContext(context);
vm.runInContext(
  fs.readFileSync("static/js/index-core.js", "utf8"),
  context,
);
context.mainTab = () => {};
context.initializeNotifications();

(async () => {
  await listeners.click();
  assert.equal(panel.hidden, false);
  assert.equal(button.attributes["aria-expanded"], "true");

  documentListeners.click({target: inside});
  assert.equal(panel.hidden, false);

  documentListeners.click({target: outside});
  assert.equal(panel.hidden, true);
  assert.equal(button.attributes["aria-expanded"], "false");

  await listeners.click();
  documentListeners.keydown({key: "Escape"});
  assert.equal(panel.hidden, true);
  assert.equal(button.focused, true);

  await context.loadNotifications();
  assert.match(notificationList.innerHTML, /data-request-group-id="GRP-1"/);
  assert.match(notificationList.innerHTML, /data-notification-type="COMBINED_REQUEST_READY"/);

  await context.openNotification({
    dataset: {
      notificationId: "1",
      notificationType: "COMBINED_REQUEST_READY",
      requestGroupId: "GRP-1",
      requestId: "REQ-CHILD-1",
      ticketId: "",
    },
  });
  assert.deepEqual(openedGroups, ["GRP-1"]);
  assert.deepEqual(openedRequests, []);

  // Live workspace path with renderRoleNav routes combined request via Request History cleanly
  let mainTabArgs = null;
  context.dashboardRequestSelection = null;
  context.renderRoleNav = () => {};
  context.mainTab = (...args) => { mainTabArgs = args; };
  await context.openNotification({
    dataset: {
      notificationId: "2",
      notificationType: "COMBINED_REQUEST_SUBMITTED",
      requestGroupId: "GRP-2",
      requestId: "",
      ticketId: "",
    },
  });
  assert.equal(context.dashboardRequestSelection.groupId, "GRP-2");
  assert.equal(context.dashboardRequestSelection.status, "");
  assert.equal(mainTabArgs[0], "workflow");
  assert.equal(mainTabArgs[2], "history");

  // Non-admin account change & ticket notifications
  context.role = "operator";
  await context.openNotification({
    dataset: {
      notificationId: "3",
      notificationType: "ACCOUNT_CHANGE_APPROVED",
      requestGroupId: "",
      requestId: "",
      ticketId: "",
    },
  });
  assert.equal(profileOpened, 1);

  await context.openNotification({
    dataset: {
      notificationId: "4",
      notificationType: "REQUEST_TICKET_UPDATED",
      requestGroupId: "",
      requestId: "",
      ticketId: "TCK-9",
    },
  });
  assert.equal(requestTicketDialog.open, true);
  assert.deepEqual(openedTickets, ["dialog-opened"]);

  // Admin notification routing to /admin tabs
  context.role = "admin";
  await context.openNotification({
    dataset: {
      notificationId: "5",
      notificationType: "ACCOUNT_REGISTERED",
      requestGroupId: "",
      requestId: "",
      ticketId: "",
    },
  });
  assert.equal(context.window.location.href, "/admin#users");

  await context.openNotification({
    dataset: {
      notificationId: "6",
      notificationType: "ACCOUNT_CHANGE_REQUESTED",
      requestGroupId: "",
      requestId: "",
      ticketId: "",
    },
  });
  assert.equal(context.window.location.href, "/admin#accountChanges");

  await context.openNotification({
    dataset: {
      notificationId: "7",
      notificationType: "REQUEST_TICKET_CREATED",
      requestGroupId: "",
      requestId: "",
      ticketId: "TCK-10",
    },
  });
  assert.equal(context.window.location.href, "/admin#tickets");

  console.log("Notification panel closes on outside click and Escape and routes notifications by type and role.");
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
