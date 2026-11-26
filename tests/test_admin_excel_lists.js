const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const root = path.join(__dirname, "..");
const adminHtml = fs.readFileSync(path.join(root, "static", "admin.html"), "utf8");
const refreshCss = fs.readFileSync(path.join(root, "static", "css", "product-refresh.css"), "utf8");
const adminJs = fs.readFileSync(path.join(root, "static", "js", "admin.js"), "utf8");

// 1. Verify HTML placement: search controls sit above the scrollable lists in both tabs.
const archiveSearchPos = adminHtml.indexOf('id="requirementArchiveSearch"');
const archiveClearPos = adminHtml.indexOf('id="requirementArchiveSearchClear"');
const archiveSummaryPos = adminHtml.indexOf('id="requirementArchiveSummary"');
const archiveListPos = adminHtml.indexOf('id="requirementArchiveList"');
assert.ok(archiveSearchPos > 0 && archiveClearPos > archiveSearchPos);
assert.ok(archiveSummaryPos > archiveClearPos && archiveListPos > archiveSummaryPos);
assert.match(adminHtml, /<div id="requirementArchiveList" class="admin-scroll-list">/);

const templateSearchPos = adminHtml.indexOf('id="processTemplateSearch"');
const templateClearPos = adminHtml.indexOf('id="processTemplateSearchClear"');
const templateSummaryPos = adminHtml.indexOf('id="processTemplateSummary"');
const templateListPos = adminHtml.indexOf('id="processTemplateList"');
assert.ok(templateSearchPos > 0 && templateClearPos > templateSearchPos);
assert.ok(templateSummaryPos > templateClearPos && templateListPos > templateSummaryPos);
assert.match(adminHtml, /<div id="processTemplateList" class="admin-scroll-list">/);
const activeSearchPos = adminHtml.indexOf('id="activeRequirementSearch"');
const activeClearPos = adminHtml.indexOf('id="activeRequirementSearchClear"');
const activeSummaryPos = adminHtml.indexOf('id="activeRequirementSummary"');
const activeListPos = adminHtml.indexOf('id="activeRequirementFile"');
assert.ok(activeSearchPos > 0 && activeClearPos > activeSearchPos);
assert.ok(activeSummaryPos > activeClearPos && activeListPos > activeSummaryPos);
assert.match(adminHtml, /<div id="activeRequirementFile" class="admin-scroll-list admin-scroll-list-compact">/);
assert.match(adminHtml, /<div class="form-grid admin-cascade-selectors"><label>Package<select id="requirementPackageCode" onchange="handleRequirementPackageChange\(this\.value\)" disabled>/);
assert.match(adminHtml, /<label>Product<select id="requirementProductCode" disabled>/);
assert.match(adminHtml, /<div class="form-grid admin-cascade-selectors"><label>Package<select id="templatePackageCode" onchange="handleTemplatePackageChange\(this\.value\)" disabled>/);
assert.match(adminHtml, /<label>Product<select id="templateProductCode" onchange="handleTemplateProductChange\(this\.value\)" disabled>/);
assert.match(adminHtml, /<label>Process<select id="templateProcessCode" disabled>/);
assert.doesNotMatch(adminHtml, /loadTemplateSuggestions/);

// 2. Verify CSS rules for search row and scrollable 5-item container.
assert.match(refreshCss, /\.admin-list-search\s*\{/);
assert.match(refreshCss, /\.admin-scroll-list\.is-scrollable\s*\{[^}]*overflow-y:\s*auto;[^}]*overscroll-behavior:\s*contain;/s);

// 3. Mock DOM + VM to test scroll capping, filtering, clear, escaping, and filtered download target.
function makeClassList(initial = []) {
  const set = new Set(initial);
  return {
    add: (...names) => names.forEach(name => set.add(name)),
    remove: (...names) => names.forEach(name => set.delete(name)),
    contains: name => set.has(name),
    toggle: (name, force) => {
      const next = force === undefined ? !set.has(name) : Boolean(force);
      if (next) set.add(name);
      else set.delete(name);
      return next;
    },
    toArray: () => [...set],
  };
}

function makeInputElement(id) {
  const listeners = {};
  return {
    id,
    value: "",
    focused: false,
    classList: makeClassList(),
    focus() { this.focused = true; },
    addEventListener(name, cb) { listeners[name] = cb; },
    dispatch(name) { listeners[name]?.(); },
  };
}

function makeButtonElement(id) {
  const listeners = {};
  return {
    id,
    classList: makeClassList(),
    addEventListener(name, cb) { listeners[name] = cb; },
    dispatch(name) { listeners[name]?.(); },
  };
}

function makeListContainer(id, cardClassName, itemHeight = 64, gap = 10) {
  let html = "";
  let children = [];
  let downloadButtons = [];
  return {
    id,
    style: {},
    scrollTop: 0,
    classList: makeClassList(["admin-scroll-list"]),
    get children() { return children; },
    get innerHTML() { return html; },
    set innerHTML(value) {
      html = String(value);
      downloadButtons = [];
      if (html.includes('class="empty"') || html.includes('class="system-message"') || html.includes('class="message"')) {
        const cls = html.includes('class="empty"') ? "empty" : "message";
        children = [{classList: makeClassList([cls]), getBoundingClientRect: () => ({top: 0, bottom: 40})}];
        return;
      }
      const cardPattern = new RegExp(`class="[^"]*\\b${cardClassName}\\b[^"]*"`, "g");
      const count = (html.match(cardPattern) || []).length;
      children = Array.from({length: count}, (_, idx) => {
        const top = idx * (itemHeight + gap);
        return {
          classList: makeClassList([cardClassName]),
          getBoundingClientRect: () => ({top, bottom: top + itemHeight}),
        };
      });
      for (const match of html.matchAll(/class="archive-download" data-index="(\d+)"/g)) {
        const listeners = {};
        downloadButtons.push({
          dataset: {index: match[1]},
          addEventListener(name, cb) { listeners[name] = cb; },
          click() { listeners.click?.(); },
        });
      }
    },
    querySelectorAll(selector) {
      if (selector === ".archive-download") return downloadButtons;
      return [];
    },
    get downloadButtons() { return downloadButtons; },
  };
}

function makeSelectElement(id) {
  return {id, innerHTML: "", value: "", disabled: true};
}

const elements = {
  requirementArchiveSearch: makeInputElement("requirementArchiveSearch"),
  requirementArchiveSearchClear: makeButtonElement("requirementArchiveSearchClear"),
  requirementArchiveSummary: {textContent: ""},
  requirementArchiveList: makeListContainer("requirementArchiveList", "requirement-archive-card", 68, 10),
  processTemplateSearch: makeInputElement("processTemplateSearch"),
  processTemplateSearchClear: makeButtonElement("processTemplateSearchClear"),
  processTemplateSummary: {textContent: ""},
  processTemplateList: makeListContainer("processTemplateList", "card", 74, 10),
  activeRequirementSearch: makeInputElement("activeRequirementSearch"),
  activeRequirementSearchClear: makeButtonElement("activeRequirementSearchClear"),
  activeRequirementSummary: {textContent: ""},
  activeRequirementFile: makeListContainer("activeRequirementFile", "requirement-file-card", 58, 8),
  requirementManagementMessage: {textContent: "", className: "hide"},
  productLibraryFile: {innerHTML: ""},
  productLibraryProducts: {innerHTML: ""},
  requirementPackageCode: makeSelectElement("requirementPackageCode"),
  requirementProductCode: makeSelectElement("requirementProductCode"),
  templatePackageCode: makeSelectElement("templatePackageCode"),
  templateProductCode: makeSelectElement("templateProductCode"),
  templateProcessCode: makeSelectElement("templateProcessCode"),
  processTemplateFile: {files: [], value: ""},
  processTemplateMessage: {innerHTML: ""},
  userList: {innerHTML: ""},
  allUserList: {innerHTML: ""},
  pendingSummary: {textContent: ""},
  accountSummary: {textContent: ""},
  usersTabCount: {hidden: true},
  accountChangesTabCount: {hidden: true},
  ticketsTabCount: {hidden: true},
};

const docListeners = {};
const winListeners = {};
const downloads = [];
const activeProductsFixture = Array.from({length: 5}, (_, idx) => ({
  productCode: `PROD-${idx + 1}`,
  originalFileName: `PROD-${idx + 1}.xlsx`,
  systemFileName: `PROD-${idx + 1}.xlsx`,
  fileSize: 2048 * (idx + 1),
  activatedAtUtc: `2026-11-2${idx}T10:00:00Z`,
  uploadedBy: "Admin",
}));
const archivesFixture = Array.from({length: 7}, (_, idx) => ({
  productCode: idx === 5 ? "BETA-9" : `PROD-${idx + 1}`,
  originalFileName: idx === 5 ? "special_<xss>.xlsx" : `req_v${idx + 1}.xlsx`,
  systemFileName: `sys_req_v${idx + 1}.xlsx`,
  fileName: `archive_file_${idx + 1}.xlsx`,
  fileSize: 1024 * (idx + 1),
  archivedAtUtc: `2026-11-1${idx}T10:00:00Z`,
  uploadedBy: idx === 5 ? "Alice" : "Bob",
}));
const templatesFixture = Array.from({length: 6}, (_, idx) => ({
  productCode: idx === 4 ? "GAMMA" : `PROD-${idx + 1}`,
  processCode: idx === 4 ? "WIRE_BOND" : `PROC-${idx + 1}`,
  fileName: idx === 4 ? "wb_<script>.xlsm" : `template_${idx + 1}.xlsx`,
  uploadedBy: idx === 4 ? "Carol" : "Admin",
  sheets: [{name: idx === 4 ? "Solder_Measurements" : `Sheet_${idx + 1}`}],
}));

let activeProducts = [...activeProductsFixture];
let templatesList = [...templatesFixture];
let confirmResult = false;
let failNextDelete = false;
const deleteCalls = [];
const previewCalls = [];
const alerts = [];

let catalogProducts = [];
const context = {
  document: {
    getElementById: id => elements[id] || null,
    querySelectorAll: () => [],
    querySelector: () => null,
    addEventListener(name, cb) { docListeners[name] = cb; },
  },
  window: {
    setInterval() {},
    addEventListener(name, cb) { winListeners[name] = cb; },
  },
  openProcessTemplatePreview(options) { previewCalls.push(options); },
  confirm: () => confirmResult,
  alert: msg => { alerts.push(msg); },
  location: {
    hash: "",
    _href: "",
    get href() { return this._href; },
    set href(val) {
      this._href = val;
      downloads.push(val);
    },
    replace() {},
  },
  getComputedStyle: () => ({
    paddingTop: "2px",
    paddingBottom: "2px",
    borderTopWidth: "0px",
    borderBottomWidth: "0px",
  }),
  fetch: async (url, options = {}) => {
    if (url === "/api/me") return {ok: true, status: 200, json: async () => ({user: {userId: 1, role: "ADMIN"}})};
    if (url === "/api/admin/work-queue-counts") return {ok: true, status: 200, json: async () => ({})};
    if (url === "/api/admin/users/pending" || url === "/api/admin/users") return {ok: true, status: 200, json: async () => ({users: []})};
    if (options.method === "DELETE" && url.startsWith("/api/admin/requirements/active")) {
      if (failNextDelete) {
        failNextDelete = false;
        return {ok: false, status: 404, json: async () => ({message: "Request failed (404)."})};
      }
      deleteCalls.push(url);
      const code = new URLSearchParams(url.split("?")[1] || "").get("productCode");
      activeProducts = activeProducts.filter(item => item.productCode !== code);
      return {ok: true, status: 200, json: async () => ({status: "COMPLETED", message: `Deleted active Data Requirement library for ${code}.`})};
    }
    if (url === "/api/admin/requirements/status") return {ok: true, status: 200, json: async () => ({productFiles: activeProducts, archivedFiles: archivesFixture, archiveCount: archivesFixture.length})};
    if (url === "/api/admin/product-library") return {ok: true, status: 200, json: async () => ({file: null, products: catalogProducts})};
    if (url.startsWith("/api/requirement?")) {
      const code = new URLSearchParams(url.split("?")[1] || "").get("productCode");
      if (code === "PROD-1") {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            status: "COMPLETED",
            processes: [{ProcessCode: "WAFER_SAW_WASH", ProcessName: "Wafer Saw Wash"}],
          }),
        };
      }
      return {
        ok: false,
        status: 503,
        json: async () => ({message: `No active Data Requirement library exists for product ${code}.`}),
      };
    }
    if (options.method === "DELETE" && url.startsWith("/api/admin/process-templates/")) {
      deleteCalls.push(url);
      const parts = url.split("/");
      const prod = decodeURIComponent(parts.at(-2));
      const proc = decodeURIComponent(parts.at(-1));
      templatesList = templatesList.filter(item => !(item.productCode === prod && item.processCode === proc));
      return {ok: true, status: 200, json: async () => ({status: "COMPLETED", message: `Deleted ${prod} / ${proc}.`})};
    }
    if (url === "/api/admin/process-templates") return {ok: true, status: 200, json: async () => ({templates: templatesList})};
    return {ok: true, status: 200, json: async () => ({})};
  },
  console,
};

vm.createContext(context);
vm.runInContext(adminJs, context);

(async () => {
  await docListeners.DOMContentLoaded();

  // Active product libraries & archive list tests
  await context.loadRequirementManagement();
  const activeList = elements.activeRequirementFile;
  assert.equal(activeList.classList.contains("is-scrollable"), true, "5 active libraries (> 3) should enable compact scroll container");
  // 3 items of height 58 + 2 gaps of 8 = 190px + 4px padding = 194px
  assert.equal(activeList.style.maxHeight, "194px");
  assert.equal(elements.activeRequirementSummary.textContent, "5 active library(ies)");
  assert.match(activeList.innerHTML, /requirement-active-grid/);
  assert.match(activeList.innerHTML, /deleteActiveRequirement\([^)]*,this\)/);
  assert.match(activeList.innerHTML, /class="danger"/);
  assert.doesNotMatch(activeList.innerHTML, /class="actions"/);

  // Filter active libraries, reset scroll, handle no-match, and Clear
  activeList.scrollTop = 90;
  elements.activeRequirementSearch.value = "prod-4 admin";
  elements.activeRequirementSearch.dispatch("input");
  assert.equal(activeList.scrollTop, 0, "filtering active libraries should reset scrollTop");
  assert.equal(activeList.classList.contains("is-scrollable"), false);
  assert.equal(activeList.style.maxHeight, "");
  assert.equal(elements.activeRequirementSummary.textContent, "Showing 1 of 5 active library(ies)");
  assert.match(activeList.innerHTML, /PROD-4\.xlsx/);

  elements.activeRequirementSearch.value = "nonexistent-active";
  elements.activeRequirementSearch.dispatch("input");
  assert.match(activeList.innerHTML, /No active Data Requirement workbooks match your search\./);
  assert.equal(elements.activeRequirementSummary.textContent, "Showing 0 of 5 active library(ies)");

  elements.activeRequirementSearchClear.dispatch("click");
  assert.equal(elements.activeRequirementSearch.value, "");
  assert.equal(elements.activeRequirementSearch.focused, true);
  assert.equal(activeList.classList.contains("is-scrollable"), true);
  assert.equal(activeList.style.maxHeight, "194px");
  assert.equal(elements.activeRequirementSummary.textContent, "5 active library(ies)");

  context.renderActiveRequirementFile(activeProductsFixture.slice(0, 2));
  assert.equal(activeList.classList.contains("is-scrollable"), false, "2 active libraries (<= 3) should not need scroll");
  assert.equal(activeList.style.maxHeight, "");
  context.renderActiveRequirementFile(activeProductsFixture);
  assert.equal(activeList.style.maxHeight, "194px");

  // Delete active requirement checks confirm guard, visible alert on failure, button busy state, and removal
  confirmResult = false;
  await context.deleteActiveRequirement("PROD-2");
  assert.equal(deleteCalls.length, 0, "cancelled confirm must not send DELETE");

  confirmResult = true;
  failNextDelete = true;
  const failBtn = {disabled: false, textContent: "Delete", isConnected: true};
  await context.deleteActiveRequirement("PROD-2", failBtn);
  assert.equal(alerts.at(-1), "Request failed (404).");
  assert.match(elements.requirementManagementMessage.className, /error/);
  assert.equal(failBtn.disabled, false);
  assert.equal(failBtn.textContent, "Delete");

  const deleteBtn = {disabled: false, textContent: "Delete", isConnected: false};
  await context.deleteActiveRequirement("PROD-2", deleteBtn);
  assert.equal(deleteCalls.length, 1);
  assert.equal(deleteCalls[0], "/api/admin/requirements/active?productCode=PROD-2");
  assert.equal(deleteBtn.disabled, true);
  assert.match(elements.requirementManagementMessage.className, /success/);
  assert.equal(elements.activeRequirementSummary.textContent, "4 active library(ies)");
  assert.doesNotMatch(activeList.innerHTML, /PROD-2\.xlsx/);
  assert.equal(activeList.style.maxHeight, "194px");

  const archiveList = elements.requirementArchiveList;
  assert.equal(archiveList.classList.contains("is-scrollable"), true, "7 archives should enable scroll container");
  // 5 items of height 68 + 4 gaps of 10 = 380px + 4px padding = 384px
  assert.equal(archiveList.style.maxHeight, "384px");
  assert.equal(elements.requirementArchiveSummary.textContent, "7 archived version(s)");
  assert.doesNotMatch(archiveList.innerHTML, /<xss>/, "HTML in archive filenames must be escaped");

  // Search filters archives, resets scroll, disables scroll when <= 5, and targets filtered download
  archiveList.scrollTop = 120;
  elements.requirementArchiveSearch.value = "beta-9 xss";
  elements.requirementArchiveSearch.dispatch("input");
  assert.equal(archiveList.scrollTop, 0, "filtering should reset scrollTop");
  assert.equal(archiveList.classList.contains("is-scrollable"), false, "1 matching archive should not need scroll");
  assert.equal(archiveList.style.maxHeight, "");
  assert.equal(elements.requirementArchiveSummary.textContent, "Showing 1 of 7 archived version(s)");
  assert.equal(archiveList.downloadButtons.length, 1);
  archiveList.downloadButtons[0].click();
  assert.match(downloads.at(-1), /\/api\/admin\/requirements\/archive\/archive_file_6\.xlsx\/download\?productCode=BETA-9/, "filtered Download button must target the filtered item, not index 0");

  // No-match archive state
  elements.requirementArchiveSearch.value = "nonexistent-workbook";
  elements.requirementArchiveSearch.dispatch("input");
  assert.match(archiveList.innerHTML, /No archived workbook versions match your search\./);
  assert.equal(archiveList.classList.contains("is-scrollable"), false);
  assert.equal(elements.requirementArchiveSummary.textContent, "Showing 0 of 7 archived version(s)");

  // Clear archive search restores all 7 items and focuses input
  elements.requirementArchiveSearchClear.dispatch("click");
  assert.equal(elements.requirementArchiveSearch.value, "");
  assert.equal(elements.requirementArchiveSearch.focused, true);
  assert.equal(archiveList.classList.contains("is-scrollable"), true);
  assert.equal(archiveList.style.maxHeight, "384px");
  assert.equal(elements.requirementArchiveSummary.textContent, "7 archived version(s)");

  // Process templates tests (6 items > 5)
  await context.loadProcessTemplates();
  const templateList = elements.processTemplateList;
  assert.equal(templateList.classList.contains("is-scrollable"), true, "6 templates should enable scroll container");
  // 5 items of height 74 + 4 gaps of 10 = 410px + 4px padding = 414px
  assert.equal(templateList.style.maxHeight, "414px");
  assert.equal(elements.processTemplateSummary.textContent, "6 stored template(s)");
  assert.doesNotMatch(templateList.innerHTML, /<script>/, "HTML in template filenames must be escaped");

  // Search by sheet name & uploader across tokens
  templateList.scrollTop = 90;
  elements.processTemplateSearch.value = "solder_measurements carol";
  elements.processTemplateSearch.dispatch("input");
  assert.equal(templateList.scrollTop, 0);
  assert.equal(templateList.classList.contains("is-scrollable"), false);
  assert.equal(templateList.style.maxHeight, "");
  assert.equal(elements.processTemplateSummary.textContent, "Showing 1 of 6 template(s)");
  assert.match(templateList.innerHTML, /WIRE_BOND/);

  // No-match template state
  elements.processTemplateSearch.value = "does-not-exist";
  elements.processTemplateSearch.dispatch("input");
  assert.match(templateList.innerHTML, /No process templates match your search\./);
  assert.equal(elements.processTemplateSummary.textContent, "Showing 0 of 6 template(s)");

  // Clear template search restores 6 items
  elements.processTemplateSearchClear.dispatch("click");
  assert.equal(elements.processTemplateSearch.value, "");
  assert.equal(elements.processTemplateSearch.focused, true);
  assert.equal(templateList.classList.contains("is-scrollable"), true);
  assert.equal(templateList.style.maxHeight, "414px");
  assert.equal(elements.processTemplateSummary.textContent, "6 stored template(s)");

  // Window resize handler recalculates without throwing
  winListeners.resize();
  assert.equal(activeList.style.maxHeight, "194px");
  assert.equal(archiveList.style.maxHeight, "384px");
  assert.equal(templateList.style.maxHeight, "414px");

  // Cascading dropdowns: empty catalog disables Package -> Product -> Process selects
  assert.equal(elements.requirementPackageCode.disabled, true);
  assert.equal(elements.requirementProductCode.disabled, true);
  assert.equal(elements.templatePackageCode.disabled, true);
  assert.equal(elements.templateProductCode.disabled, true);
  assert.equal(elements.templateProcessCode.disabled, true);
  assert.match(elements.requirementPackageCode.innerHTML, /Upload Product Library first/);

  // Load active + inactive catalog items and verify cascading filtering
  catalogProducts = [
    {packageCode: "PKG-1", packageName: "Package One", productCode: "PROD-1", productName: "Product One", status: "ACTIVE"},
    {packageCode: "PKG-1", packageName: "Package One", productCode: "PROD-2", productName: "Product Two", status: "ACTIVE"},
    {packageCode: "PKG-2", packageName: "Package Two", productCode: "PROD-3", productName: "Product Three", status: "INACTIVE"},
  ];
  await context.loadRequirementManagement(true);
  assert.equal(elements.requirementPackageCode.disabled, false);
  assert.equal(elements.templatePackageCode.disabled, false);
  assert.match(elements.requirementPackageCode.innerHTML, /Package One \(PKG-1\)/);
  assert.doesNotMatch(elements.requirementPackageCode.innerHTML, /PKG-2/);
  assert.equal(elements.requirementProductCode.disabled, true);

  elements.requirementPackageCode.value = "PKG-1";
  context.handleRequirementPackageChange("PKG-1");
  assert.equal(elements.requirementProductCode.disabled, false);
  assert.match(elements.requirementProductCode.innerHTML, /Product One \(PROD-1\)/);
  assert.match(elements.requirementProductCode.innerHTML, /Product Two \(PROD-2\)/);

  elements.templatePackageCode.value = "PKG-1";
  context.handleTemplatePackageChange("PKG-1");
  assert.equal(elements.templateProductCode.disabled, false);
  assert.equal(elements.templateProcessCode.disabled, true);

  elements.templateProductCode.value = "PROD-1";
  await context.handleTemplateProductChange("PROD-1");
  assert.equal(elements.templateProcessCode.disabled, false);
  assert.match(elements.templateProcessCode.innerHTML, /value="WAFER_SAW_WASH">1\. Wafer Saw Wash \(WAFER_SAW_WASH\)<\/option>/);

  elements.templateProductCode.value = "PROD-2";
  await context.handleTemplateProductChange("PROD-2");
  assert.equal(elements.templateProcessCode.disabled, true);
  assert.match(elements.templateProcessCode.innerHTML, /Upload Data Requirement workbook for this Product first/);

  // Preserves selected Package -> Product -> Process on loadProcessTemplates refresh
  elements.templateProductCode.value = "PROD-1";
  await context.handleTemplateProductChange("PROD-1");
  elements.templateProcessCode.value = "WAFER_SAW_WASH";
  await context.loadProcessTemplates();
  assert.equal(elements.templatePackageCode.value, "PKG-1");
  assert.equal(elements.templateProductCode.value, "PROD-1");
  assert.equal(elements.templateProcessCode.value, "WAFER_SAW_WASH");

  // Stored template cards expose Preview, Download, and Delete actions
  assert.match(templateList.innerHTML, /previewStoredProcessTemplate\(/);
  assert.match(templateList.innerHTML, /downloadStoredProcessTemplate\(/);
  assert.match(templateList.innerHTML, /deleteStoredProcessTemplate\(/);
  context.previewStoredProcessTemplate("GAMMA", "WIRE_BOND");
  assert.equal(previewCalls.at(-1).productCode, "GAMMA");
  assert.equal(previewCalls.at(-1).processCode, "WIRE_BOND");

  const deletesBefore = deleteCalls.length;
  confirmResult = false;
  await context.deleteStoredProcessTemplate("GAMMA", "WIRE_BOND");
  assert.equal(deleteCalls.length, deletesBefore, "cancelled confirm must not delete template");

  confirmResult = true;
  const tplDeleteBtn = {disabled: false, textContent: "Delete", isConnected: false};
  await context.deleteStoredProcessTemplate("GAMMA", "WIRE_BOND", tplDeleteBtn);
  assert.equal(deleteCalls.at(-1), "/api/admin/process-templates/GAMMA/WIRE_BOND");
  assert.equal(elements.processTemplateSummary.textContent, "5 stored template(s)");
  assert.doesNotMatch(templateList.innerHTML, /WIRE_BOND/);

  console.log("Admin Console archive and process template scroll/search lists passed.");
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
