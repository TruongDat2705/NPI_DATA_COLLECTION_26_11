const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

function makeElement(initial = {}) {
  const listeners = {};
  return {
    value: "",
    textContent: "",
    innerHTML: "",
    listeners,
    addEventListener(name, cb) { listeners[name] = cb; },
    ...initial,
  };
}

const dom = {
  accountRoleFilter: makeElement({value: "ALL"}),
  accountSummary: makeElement(),
  allUserList: makeElement(),
};

const adminHtml = fs.readFileSync("static/admin.html", "utf8");
assert.match(adminHtml, /<select id="accountRoleFilter">/);
assert.match(adminHtml, /<option value="ALL">All roles<\/option>/);
assert.match(adminHtml, /<option value="ADMIN">Admin<\/option>/);
assert.match(adminHtml, /<option value="OWNER">Owner<\/option>/);
assert.match(adminHtml, /<option value="OPERATOR">Operator<\/option>/);

let accounts = [
  {user_id: 1, display_name: "Admin One", username: "admin1", approved_role: "ADMIN", account_status: "ACTIVE"},
  {user_id: 2, display_name: "Owner One", username: "owner1", approved_role: "OWNER", account_status: "ACTIVE"},
  {user_id: 3, display_name: "Saw MS", username: "SAWOP", approved_role: "OPERATOR", account_status: "ACTIVE"},
  {user_id: 4, display_name: "Pending Op", username: "pendingop", approved_role: null, requested_role: "OPERATOR", account_status: "PENDING"},
];

const context = {
  document: {
    getElementById: id => dom[id] || null,
    addEventListener() {},
  },
  window: {setInterval() {}},
  location: {hash: ""},
  fetch: async url => {
    if (url === "/api/me") {
      return {ok: true, status: 200, json: async () => ({user: {userId: 1, role: "ADMIN"}})};
    }
    if (url === "/api/admin/users") {
      return {ok: true, status: 200, json: async () => ({users: accounts})};
    }
    throw new Error(`Unexpected URL: ${url}`);
  },
  console,
};

vm.createContext(context);
vm.runInContext(fs.readFileSync("static/js/admin.js", "utf8"), context);

async function main() {
  await context.loadAllUsers();
  assert.equal(dom.accountSummary.textContent, "4 account(s)");
  assert.match(dom.allUserList.innerHTML, /Admin One/);
  assert.match(dom.allUserList.innerHTML, /Owner One/);
  assert.match(dom.allUserList.innerHTML, /Saw MS/);

  dom.accountRoleFilter.value = "OPERATOR";
  context.renderAllUsers();
  assert.equal(dom.accountSummary.textContent, "Showing 2 of 4 account(s)");
  assert.match(dom.allUserList.innerHTML, /Saw MS/);
  assert.match(dom.allUserList.innerHTML, /Pending Op/);
  assert.doesNotMatch(dom.allUserList.innerHTML, /Admin One/);
  assert.doesNotMatch(dom.allUserList.innerHTML, /Owner One/);

  dom.accountRoleFilter.value = "OWNER";
  context.renderAllUsers();
  assert.equal(dom.accountSummary.textContent, "Showing 1 of 4 account(s)");
  assert.match(dom.allUserList.innerHTML, /Owner One/);
  assert.doesNotMatch(dom.allUserList.innerHTML, /Saw MS/);

  dom.accountRoleFilter.value = "ADMIN";
  context.renderAllUsers();
  assert.equal(dom.accountSummary.textContent, "Showing 1 of 4 account(s)");
  assert.match(dom.allUserList.innerHTML, /Admin One/);

  accounts = accounts.filter(item => item.approved_role !== "ADMIN");
  await context.loadAllUsers();
  assert.equal(dom.accountSummary.textContent, "Showing 0 of 3 account(s)");
  assert.equal(dom.allUserList.innerHTML, '<div class="empty">No accounts match the selected role.</div>');

  console.log("Admin user role filter renders and filters accounts accurately.");
}

main().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
