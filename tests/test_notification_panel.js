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
const notificationList = {innerHTML: ""};
const notificationResponse = {
  unreadCount: 1,
  notifications: [{
    notification_id: 1,
    request_id: "REQ-CHILD-1",
    request_group_id: "GRP-1",
    ticket_id: null,
    title: "Combined request ready",
    message: "Two processes are ready for review.",
    is_read: 0,
    created_at_utc: "2026-10-22T10:00:00",
  }],
};
const elements = {
  notificationButton: button,
  notificationWidget: widget,
  notificationPanel: panel,
  notificationList,
};
const context = {
  console,
  document: {
    addEventListener(name, callback) { documentListeners[name] = callback; },
    getElementById(id) { return elements[id] || null; },
  },
  async fetchJson(url) {
    if (url === "/api/notifications") return notificationResponse;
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

  await context.openNotification({
    dataset: {
      notificationId: "1",
      requestGroupId: "GRP-1",
      requestId: "REQ-CHILD-1",
      ticketId: "",
    },
  });
  assert.deepEqual(openedGroups, ["GRP-1"]);
  assert.deepEqual(openedRequests, []);

  console.log("Notification panel closes on outside click and Escape.");
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
