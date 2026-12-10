const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const root = path.join(__dirname, "..");

function escapeBasic(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function makeFakeResponse(status, body) {
  return {
    ok: status >= 200 && status < 300,
    status,
    async json() {
      return body;
    },
    clone() {
      return makeFakeResponse(status, body);
    },
  };
}

async function runTests() {
  // 1. HTML script load order, CSP compatibility (no inline <script>, no external CDNs, no unsafe target="_blank")
  const htmlPages = [
    {file: "index.html", nextScript: "/static/js/index-state.js"},
    {file: "admin.html", nextScript: "/static/js/ticket-attachments.js"},
    {file: "login.html", nextScript: "/static/js/login.js"},
    {file: "register.html", nextScript: "/static/js/register.js"},
  ];
  for (const {file, nextScript} of htmlPages) {
    const html = fs.readFileSync(path.join(root, "static", file), "utf8");
    const scripts = [...html.matchAll(/<script\b([^>]*)>([\s\S]*?)<\/script>/gi)];
    assert.ok(scripts.length > 0, `${file} must load scripts`);
    for (const [, attrs, body] of scripts) {
      assert.match(attrs, /\bsrc="\/static\/js\/[^"]+"/, `${file} must only load local /static/js/ scripts`);
      assert.equal(body.trim(), "", `${file} must not contain inline <script> bodies`);
    }
    const srcs = scripts.map(([, attrs]) => attrs.match(/\bsrc="([^"]+)"/)[1]);
    assert.equal(srcs[0].split("?")[0], "/static/js/csrf.js", `${file} must load csrf.js first`);
    assert.equal(srcs[1].split("?")[0], nextScript, `${file} must preserve classic script load order`);
    assert.doesNotMatch(html, /https?:\/\//i, `${file} must not reference external origins`);
    for (const anchor of html.matchAll(/<a\b[^>]*target="_blank"[^>]*>/gi)) {
      assert.match(anchor[0], /rel="[^"]*noopener[^"]*noreferrer[^"]*"/i);
    }
  }

  // 2. requirements.js: ProcessName XSS escaping & process document URL validation
  {
    const listEl = {innerHTML: ""};
    const dialog = {
      querySelector(sel) {
        if (sel === ".process-documents-list") return listEl;
        return null;
      },
    };
    const ctx = {
      currentUser: {role: "OWNER"},
      E: escapeBasic,
      escapeHtml: escapeBasic,
      document: {getElementById: () => null},
    };
    vm.createContext(ctx);
    vm.runInContext(fs.readFileSync(path.join(root, "static/js/requirements.js"), "utf8"), ctx);

    const reqHtml = ctx.processRequirement([{
      ProcessName: '<img src=x onerror="alert(1)">',
      ProcessCode: "P1",
      DataCollection: [],
    }], "PROD1");
    assert.doesNotMatch(reqHtml, /<img\b/i);
    assert.match(reqHtml, /&lt;img src=x onerror=&quot;alert\(1\)&quot;&gt;/);

    ctx.renderProcessDocumentsDialogList(dialog, [
      {documentId: "1", fileName: "evil1.pdf", downloadUrl: "javascript:alert(1)"},
      {documentId: "2", fileName: "evil2.pdf", downloadUrl: "data:text/html,<script>alert(1)</script>"},
      {documentId: "3", fileName: "evil3.pdf", downloadUrl: "//evil.example/file.pdf"},
      {documentId: "4", fileName: "evil4.pdf", downloadUrl: "https://evil.example/file.pdf"},
      {documentId: "5", fileName: "good.pdf", downloadUrl: "/api/process-documents/P1/S1/5/download"},
    ]);
    assert.doesNotMatch(listEl.innerHTML, /javascript:|data:text\/html|evil\.example/i);
    assert.match(listEl.innerHTML, /href="\/api\/process-documents\/P1\/S1\/5\/download"/);
    assert.equal((listEl.innerHTML.match(/disabled>Unavailable<\/button>/g) || []).length, 4);
  }

  // 3. request-details.js: openRequest XSS escaping & uploadArea inline onclick injection
  {
    let workHtml = "";
    const ctx = {
      role: "owner",
      currentRequest: null,
      navigationState: {},
      E: escapeBasic,
      J: value => escapeBasic(JSON.stringify(value ?? "")),
      workflowStatusLabel: v => v,
      workflowNextStep: v => v,
      dataTable: () => "",
      submissionActionsId: id => `submission-actions-${id}`,
      submissionActionButtons: () => "",
      formatSubmissionTimestamp: () => "",
      document: {
        querySelectorAll: () => [],
        getElementById: id => (id === "work" ? {set innerHTML(v) { workHtml = v; }} : null),
      },
      async fetchJson() {
        return {
          request_id: "REQ-1",
          product_name: "<script>alert('prod')</script>",
          process_name: "<img src=x onerror=alert('proc')>",
          status: "PENDING_REQUEST",
          assigned_operator_name: "Op",
          submissions: [],
          items: [],
          timeline: [],
          request_group: {
            group_id: "GRP-1",
            group_name: "G1",
            processes: [{
              request_id: "REQ-1",
              process_order: "<svg onload=alert(1)>",
              process_name: "Bond",
              items: [],
            }],
          },
        };
      },
    };
    vm.createContext(ctx);
    vm.runInContext(fs.readFileSync(path.join(root, "static/js/request-details.js"), "utf8"), ctx);

    await ctx.openRequest("REQ-1", "request-list");
    assert.doesNotMatch(workHtml, /<script>|<img\b|<svg\b/i);
    assert.match(workHtml, /&lt;script&gt;alert\(&#039;prod&#039;\)&lt;\/script&gt;/);
    assert.match(workHtml, /&lt;img src=x onerror=alert\(&#039;proc&#039;\)&gt;/);
    assert.match(workHtml, /&lt;svg onload=alert\(1\)&gt;/);

    const maliciousId = "REQ-1',alert(1),'";
    const uploadMarkup = ctx.uploadArea(maliciousId, "", false, false, "");
    assert.doesNotMatch(uploadMarkup, /uploadExcel\(\s*'REQ-1',alert\(1\),'/);
    assert.match(uploadMarkup, /&quot;REQ-1&#39;,alert\(1\),&#39;&quot;/);
  }

  // 4. submissions.js: single-quote breakout in submissionActionButtons & image.index/startRow injection
  {
    const work = {innerHTML: "", querySelectorAll: () => []};
    const ctx = {
      document: {
        getElementById(id) {
          if (id === "work") return work;
          if (id === "previewDownloadButton") return {addEventListener() {}};
          return null;
        },
        addEventListener() {},
        querySelector: () => null,
      },
      window: {},
      previewReturnHtml: null,
      currentSubmission: null,
      selection: null,
      loadCurrentUser() {},
      E: escapeBasic,
      J: value => escapeBasic(JSON.stringify(value ?? "")),
      async fetchJson() {
        return {
          fileName: "wb.xlsx",
          sheetName: "Sheet1",
          sheets: ["Sheet1"],
          startRow: '1" onerror="alert(1)',
          columnLabels: ["A"],
          rows: [["val"]],
          images: [
            {index: '0" onerror="alert(1)', row: 1, column: 1},
            {index: 0, row: 1, column: 1},
          ],
        };
      },
    };
    vm.createContext(ctx);
    vm.runInContext(fs.readFileSync(path.join(root, "static/js/submissions.js"), "utf8"), ctx);

    const btns = ctx.submissionActionButtons("SUB-1');alert(1)//");
    assert.doesNotMatch(btns, /location\.href='\/api\/submissions\//);
    const hrefHandlerMatch = btns.match(/onclick="(location\.href=[^"]+)"/);
    assert.ok(hrefHandlerMatch, "Download button must have onclick location.href handler");
    const decodedHandler = hrefHandlerMatch[1].replace(
      /&(amp|lt|gt|quot|#39);/g,
      entity => ({"&amp;": "&", "&lt;": "<", "&gt;": ">", "&quot;": '"', "&#39;": "'"})[entity],
    );
    const navSandbox = {
      location: {href: ""},
      alert() { throw new Error("Unexpected JS execution via submissionId breakout"); },
    };
    vm.runInNewContext(decodedHandler, navSandbox);
    assert.equal(
      navSandbox.location.href,
      `/api/submissions/${encodeURIComponent("SUB-1');alert(1)//")}/download`,
    );

    await ctx.openPreview("SUB-1", "Sheet1");
    assert.doesNotMatch(work.innerHTML, /onerror=/i);
    assert.equal((work.innerHTML.match(/workbook-cell-image/g) || []).length, 1);
  }

  // 5. combined-requests.js: process_order XSS escaping
  {
    let workHtml = "";
    const ctx = {
      role: "owner",
      requestDetailSequence: 0,
      navigationState: {listStatus: ""},
      currentCombinedGroupId: null,
      currentCombinedSubmissionIds: {},
      currentCombinedRequestIds: [],
      E: escapeBasic,
      J: value => escapeBasic(JSON.stringify(value ?? "")),
      workflowStatusLabel: v => v,
      workflowNextStep: v => v,
      dataTable: () => "",
      submissionActionsId: id => `sub-${id}`,
      submissionActionButtons: () => "",
      uploadArea: () => "",
      processTemplateDownloadArea: () => "",
      checkProcessTemplateAvailability() {},
      formatSubmissionTimestamp: v => v,
      document: {
        getElementById: id => (id === "work" ? {isConnected: true, set innerHTML(v) { workHtml = v; }} : null),
        querySelectorAll: () => [],
      },
      async fetchJson() {
        return {
          group_id: "GRP-1",
          group_name: "G1",
          status: "PENDING_REQUEST",
          product_code: "P1",
          processes: [{
            request_id: "REQ-1",
            process_order: "<img src=x onerror=alert(1)>",
            process_name: "Proc",
            process_code: "P",
            status: "PENDING_REQUEST",
            items: [],
          }],
        };
      },
    };
    vm.createContext(ctx);
    vm.runInContext(fs.readFileSync(path.join(root, "static/js/request-details.js"), "utf8"), ctx);
    vm.runInContext(fs.readFileSync(path.join(root, "static/js/combined-requests.js"), "utf8"), ctx);

    await ctx.openRequestGroup("GRP-1");
    assert.doesNotMatch(workHtml, /<img\b/i);
    assert.match(workHtml, /&lt;img src=x onerror=alert\(1\)&gt;/);
  }

  // 6. analysis.js: SVG XSS in controlChartSvg & boxPlotSvg, and full CSV formula neutralization
  {
    let csvBlob;
    let createdLink;
    const ctx = {
      Blob,
      URL: {
        createObjectURL(blob) { csvBlob = blob; return "blob:sec"; },
        revokeObjectURL() {},
      },
      escapeHtml: escapeBasic,
      document: {
        getElementById: id => (id === "analysisParameter" ? {value: "0"} : null),
        createElement() {
          createdLink = {click() {}, remove() {}};
          return createdLink;
        },
        body: {appendChild() {}},
      },
      alert(msg) { throw new Error(msg); },
    };
    vm.createContext(ctx);
    vm.runInContext(fs.readFileSync(path.join(root, "static/js/analysis.js"), "utf8"), ctx);

    const xssColumn = {
      header: "</text><script>alert(1)</script>",
      unit: "</title><img src=x onerror=alert(1)>",
      lsl: "<svg onload=alert(1)>",
      usl: "<img src=x onerror=alert(2)>",
      values: [1.0, 2.0, 3.0],
      xAxes: [{column: "Lot", level: 1}],
      xHierarchyValues: [["A"], ["B"], ["A"]],
    };
    const controlSvg = ctx.controlChartSvg([1.0, 2.0, 3.0], xssColumn, 1);
    assert.doesNotMatch(controlSvg, /<script>|<img\b/i);
    assert.match(controlSvg, /&lt;\/title&gt;&lt;img src=x onerror=alert\(1\)&gt;/);

    const boxSvg = ctx.boxPlotSvg([1.0, 2.0, 3.0], xssColumn, 0, 1);
    assert.doesNotMatch(boxSvg, /<img\b|onload=/i);

    ctx.currentAnalysisData = {
      requestId: "REQ-SEC",
      submissionId: "SUB-SEC",
      submission: {
        version: "../evil",
        fileName: "+SUM(1,2).xlsx",
        uploadedBy: "\tadmin",
        uploadedAt: "2026-11-26T00:00:00Z",
      },
      sheets: [{
        name: "@Sheet",
        columns: [{
          header: "\rHEADER",
          dataCode: "DC",
          dataName: "-2+3",
          unit: " =1+1",
          lsl: 0,
          target: 2,
          usl: 5,
          values: [1.5, 2.5],
          xAxes: [{column: "=CMD|' /C calc'!A0", level: 1}],
          xHierarchyValues: [["\tLOT-1"], ["\rLOT-2"]],
        }],
      }],
    };
    ctx.currentQcTool = "histogram";
    ctx.exportAnalysisCsv();
    const csv = await csvBlob.text();
    assert.match(csv, /"'\+SUM\(1,2\)\.xlsx"/);
    assert.match(csv, /"'\tadmin"/);
    assert.match(csv, /"'@Sheet"/);
    assert.match(csv, /"'\rHEADER"/);
    assert.match(csv, /"'-2\+3"/);
    assert.match(csv, /"' =1\+1"/);
    assert.match(csv, /"'=CMD\|' \/C calc'!A0"/);
    assert.match(csv, /"'\tLOT-1"/);
    assert.match(csv, /"'\rLOT-2"/);
    assert.equal(createdLink.download, "REQ-SEC-v___evil-DC.csv");
  }

  // 7. ticket-attachments.js & template-download.js: URL scheme validation
  {
    let dialog;
    function makeEl(tagName) {
      const el = {
        tagName,
        children: [],
        hidden: false,
        href: "",
        src: "",
        attributes: {},
        removeAttribute(name) { delete this.attributes[name]; },
        addEventListener() {},
        replaceChildren(...kids) { this.children = kids; },
        showModal() { this.open = true; },
        close() { this.open = false; },
        querySelector(sel) { return this.elements?.[sel] || null; },
      };
      if (tagName === "dialog") {
        Object.defineProperty(el, "innerHTML", {
          set() {
            this.elements = {
              ".ticket-attachment-preview-title": makeEl("strong"),
              ".ticket-attachment-preview-close": makeEl("button"),
              ".ticket-attachment-preview-content": makeEl("main"),
              ".ticket-attachment-download": makeEl("a"),
            };
          },
        });
      }
      return el;
    }
    const ctx = {
      document: {
        body: {appendChild(el) { dialog = el; }},
        addEventListener() {},
        createElement: makeEl,
        getElementById: () => dialog || null,
      },
    };
    vm.createContext(ctx);
    vm.runInContext(fs.readFileSync(path.join(root, "static/js/ticket-attachments.js"), "utf8"), ctx);

    const badMarkup = ctx.ticketAttachmentMarkup({
      fileName: "x.png",
      url: "javascript:alert(1)",
      viewUrl: "data:text/html,<script>alert(1)</script>",
      mimeType: "image/png",
    });
    assert.doesNotMatch(badMarkup, /javascript:|data:text\/html|<img\b/i);

    ctx.openTicketAttachmentPreview("javascript:alert(1)", "https://evil.example/a.pdf", "a.pdf", "application/pdf");
    const preview = dialog.querySelector(".ticket-attachment-preview-content");
    const download = dialog.querySelector(".ticket-attachment-download");
    assert.equal(preview.children.length, 0);
    assert.equal(download.hidden, true);
    assert.equal(download.href, "");
  }

  {
    const navigations = [];
    const bodyEl = {innerHTML: "", querySelectorAll: () => []};
    const downloadBtn = {hidden: false, onclick: null};
    const dialog = {
      querySelector(sel) {
        if (sel === ".template-preview-body") return bodyEl;
        if (sel === ".template-preview-download-button") return downloadBtn;
        return null;
      },
    };
    const ctx = {
      window: {location: {assign(u) { navigations.push(u); }}},
      document: {getElementById: () => null},
    };
    vm.createContext(ctx);
    vm.runInContext(fs.readFileSync(path.join(root, "static/js/template-download.js"), "utf8"), ctx);

    for (const bad of ["javascript:alert(1)", "data:text/html,hi", "//evil.example/x", "https://evil.example/x", "/ok\nSet-Cookie:a=1"]) {
      await ctx.downloadProcessTemplate(bad);
    }
    assert.deepEqual(navigations, []);

    ctx._renderTemplatePreviewBody(dialog, {
      downloadUrl: "javascript:alert(1)",
      imageBaseUrl: "https://evil.example/img",
      sheetName: "S1",
      startRow: 1,
      columnLabels: ["A"],
      rows: [["val"]],
      images: [{index: 0, row: 1, column: 1}],
    });
    assert.equal(downloadBtn.hidden, true);
    assert.equal(downloadBtn.onclick, null);
    assert.doesNotMatch(bodyEl.innerHTML, /evil\.example|<img\b/i);
  }

  // 8. dashboard.js: prototype key safety in rolePie / dashboardQuickActions
  {
    const ctx = {
      E: escapeBasic,
      J: value => escapeBasic(JSON.stringify(value ?? "")),
      currentUser: {role: "constructor"},
      formatRole: v => v,
    };
    vm.createContext(ctx);
    vm.runInContext(fs.readFileSync(path.join(root, "static/js/dashboard.js"), "utf8"), ctx);

    const pie = ctx.roleBreakdown("Stats", {toString: 3});
    assert.doesNotMatch(pie, /native code/i);
    assert.equal(ctx.dashboardQuickActions(), "");
  }

  // 9. csrf.js contract: cookie parsing, mutating headers, FormData preservation, missing token fetch, 403 CSRF_ERROR single retry
  {
    const calls = [];
    let csrfFailuresLeft = 1;
    const ctx = {
      Headers,
      document: {cookie: "evil_npi_csrf_token=wrong; npi_csrf_token=tok%2F123; other=1"},
      async fetch(url, options) {
        calls.push({url, options});
        if (url === "/api/auth/csrf-token") {
          return makeFakeResponse(200, {csrfToken: "fresh-token-999"});
        }
        if (url === "/api/retry-test" && csrfFailuresLeft > 0) {
          csrfFailuresLeft -= 1;
          return makeFakeResponse(403, {status: "CSRF_ERROR", message: "expired"});
        }
        if (url === "/api/always-csrf-fail") {
          return makeFakeResponse(403, {status: "CSRF_ERROR", message: "still invalid"});
        }
        return makeFakeResponse(200, {ok: true});
      },
    };
    vm.createContext(ctx);
    vm.runInContext(fs.readFileSync(path.join(root, "static/js/csrf.js"), "utf8"), ctx);

    assert.equal(ctx.getCsrfToken(), "tok/123");

    // GET does not attach X-CSRF-Token
    await ctx.csrfFetch("/api/me");
    assert.equal(calls.at(-1).options.headers, undefined);

    // POST JSON attaches X-CSRF-Token and keeps Content-Type
    await ctx.csrfFetch("/api/items", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: "{}",
    });
    assert.equal(calls.at(-1).options.headers["Content-Type"], "application/json");
    assert.equal(calls.at(-1).options.headers["X-CSRF-Token"], "tok/123");

    // POST FormData attaches X-CSRF-Token without setting Content-Type
    await ctx.csrfFetch("/api/upload", {method: "POST", body: {isFormData: true}});
    assert.equal(calls.at(-1).options.headers["X-CSRF-Token"], "tok/123");
    assert.equal(calls.at(-1).options.headers["Content-Type"], undefined);

    // DELETE attaches X-CSRF-Token
    await ctx.csrfFetch("/api/items/1", {method: "DELETE"});
    assert.equal(calls.at(-1).options.headers["X-CSRF-Token"], "tok/123");

    // 403 CSRF_ERROR refreshes via /api/auth/csrf-token and retries once with fresh token
    const retryRes = await ctx.csrfFetch("/api/retry-test", {method: "POST"});
    assert.equal(retryRes.status, 200);
    assert.equal(calls.at(-2).url, "/api/auth/csrf-token");
    assert.equal(calls.at(-1).url, "/api/retry-test");
    assert.equal(calls.at(-1).options.headers["X-CSRF-Token"], "fresh-token-999");

    // Persistent 403 CSRF_ERROR stops after 1 retry (no infinite loop)
    const beforeFail = calls.length;
    const failRes = await ctx.csrfFetch("/api/always-csrf-fail", {method: "POST"});
    assert.equal(failRes.status, 403);
    assert.equal(calls.length - beforeFail, 3); // initial POST + token refresh + 1 retry

    // Missing cookie fetches /api/auth/csrf-token before POST
    const emptyCookieCalls = [];
    const ctx2 = {
      document: {cookie: ""},
      async fetch(url, options) {
        emptyCookieCalls.push({url, options});
        if (url === "/api/auth/csrf-token") {
          return makeFakeResponse(200, {csrfToken: "bootstrapped-token"});
        }
        return makeFakeResponse(200, {ok: true});
      },
    };
    vm.createContext(ctx2);
    vm.runInContext(fs.readFileSync(path.join(root, "static/js/csrf.js"), "utf8"), ctx2);
    await ctx2.csrfFetch("/api/auth/login", {method: "POST"});
    assert.equal(emptyCookieCalls[0].url, "/api/auth/csrf-token");
    assert.equal(emptyCookieCalls[1].url, "/api/auth/login");
    assert.equal(emptyCookieCalls[1].options.headers["X-CSRF-Token"], "bootstrapped-token");
  }

  // 10. All state-changing fetch entry points wire through csrfFetch when csrf.js is loaded
  {
    const recorded = [];
    const baseCtx = () => ({
      document: {
        cookie: "npi_csrf_token=csrf-wire-token",
        getElementById: () => null,
        querySelector: () => null,
        querySelectorAll: () => [],
        addEventListener() {},
      },
      window: {
        location: {replace() {}, assign() {}},
        confirm: () => true,
        prompt: () => "secret-pass",
        alert() {},
        addEventListener() {},
      },
      location: {replace() {}, hash: ""},
      alert() {},
      confirm: () => true,
      async fetch(url, options = {}) {
        recorded.push({url, options});
        return makeFakeResponse(200, {status: "OK", message: "ok", user: {userId: 1, role: "ADMIN"}, csrfToken: "rotated-tok"});
      },
    });

    // dashboard.js fetchJson
    const dashCtx = baseCtx();
    vm.createContext(dashCtx);
    vm.runInContext(fs.readFileSync(path.join(root, "static/js/csrf.js"), "utf8"), dashCtx);
    vm.runInContext(fs.readFileSync(path.join(root, "static/js/dashboard.js"), "utf8"), dashCtx);
    await dashCtx.fetchJson("/api/test-dash", {method: "POST"});
    assert.equal(recorded.at(-1).options.headers["X-CSRF-Token"], "csrf-wire-token");

    // admin.js api
    const adminCtx = baseCtx();
    vm.createContext(adminCtx);
    vm.runInContext(fs.readFileSync(path.join(root, "static/js/csrf.js"), "utf8"), adminCtx);
    vm.runInContext(fs.readFileSync(path.join(root, "static/js/admin.js"), "utf8"), adminCtx);
    await adminCtx.api("/api/admin/test", {method: "DELETE"});
    assert.equal(recorded.at(-1).options.headers["X-CSRF-Token"], "csrf-wire-token");

    // template-download.js _templateFetchJson (admin.html fallback without fetchJson)
    const tmplCtx = baseCtx();
    vm.createContext(tmplCtx);
    vm.runInContext(fs.readFileSync(path.join(root, "static/js/csrf.js"), "utf8"), tmplCtx);
    vm.runInContext(fs.readFileSync(path.join(root, "static/js/template-download.js"), "utf8"), tmplCtx);
    await tmplCtx._templateFetchJson("/api/process-templates/preview-draft", {method: "POST"});
    assert.equal(recorded.at(-1).options.headers["X-CSRF-Token"], "csrf-wire-token");

    // index-core.js signOut & deleteOwnAccount
    const coreCtx = baseCtx();
    const logoutBtn = {disabled: false, textContent: "Log Out"};
    const feedbackEl = {textContent: "", className: ""};
    coreCtx.document.getElementById = id => {
      if (id === "logoutButton") return logoutBtn;
      if (id === "profileFeedback") return feedbackEl;
      return null;
    };
    coreCtx.fetchJson = async () => ({request: null});
    vm.createContext(coreCtx);
    vm.runInContext(fs.readFileSync(path.join(root, "static/js/csrf.js"), "utf8"), coreCtx);
    vm.runInContext(fs.readFileSync(path.join(root, "static/js/index-core.js"), "utf8"), coreCtx);
    await coreCtx.signOut();
    assert.equal(recorded.at(-1).url, "/api/auth/logout");
    assert.equal(recorded.at(-1).options.headers["X-CSRF-Token"], "csrf-wire-token");
    await coreCtx.deleteOwnAccount();
    assert.equal(recorded.at(-1).url, "/api/auth/delete-account");
    assert.equal(recorded.at(-1).options.headers["X-CSRF-Token"], "csrf-wire-token");

    // login.js submit
    const loginCtx = baseCtx();
    let loginSubmit;
    const loginEls = {
      loginForm: {addEventListener(ev, fn) { if (ev === "submit") loginSubmit = fn; }},
      username: {value: "alice", focus() {}},
      password: {value: "password1234", type: "password", focus() {}},
      signInButton: {disabled: false, textContent: "Sign In"},
      showPasswordButton: {addEventListener() {}, setAttribute() {}},
      message: {textContent: "", className: ""},
    };
    loginCtx.document.getElementById = id => loginEls[id] || null;
    vm.createContext(loginCtx);
    vm.runInContext(fs.readFileSync(path.join(root, "static/js/csrf.js"), "utf8"), loginCtx);
    vm.runInContext(fs.readFileSync(path.join(root, "static/js/login.js"), "utf8"), loginCtx);
    await loginSubmit({preventDefault() {}});
    assert.equal(recorded.at(-1).url, "/api/auth/login");
    assert.equal(recorded.at(-1).options.headers["X-CSRF-Token"], "csrf-wire-token");

    // register.js submit
    const regCtx = baseCtx();
    let regSubmit;
    const regEls = {
      registerForm: {addEventListener(ev, fn) { if (ev === "submit") regSubmit = fn; }, reset() {}, hidden: false},
      displayName: {value: "Bob", focus() {}},
      username: {value: "bob", focus() {}},
      password: {value: "longpassword123", type: "password", focus() {}},
      confirmPassword: {value: "longpassword123", type: "password", focus() {}},
      requestedRole: {value: "OPERATOR"},
      registerButton: {disabled: false, textContent: "Register"},
      showPasswordButton: {addEventListener() {}, setAttribute() {}},
      message: {textContent: "", className: ""},
    };
    regCtx.document.getElementById = id => regEls[id] || null;
    vm.createContext(regCtx);
    vm.runInContext(fs.readFileSync(path.join(root, "static/js/csrf.js"), "utf8"), regCtx);
    vm.runInContext(fs.readFileSync(path.join(root, "static/js/register.js"), "utf8"), regCtx);
    await regSubmit({preventDefault() {}});
    assert.equal(recorded.at(-1).url, "/api/auth/register");
    assert.equal(recorded.at(-1).options.headers["X-CSRF-Token"], "csrf-wire-token");
    const regBody = JSON.parse(recorded.at(-1).options.body);
    assert.equal("email" in regBody, false);
    assert.equal(regBody.username, "bob");
  }

  console.log("Frontend security abuse tests (XSS, URL scheme, CSV injection, CSRF contract) passed.");
}

runTests().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
