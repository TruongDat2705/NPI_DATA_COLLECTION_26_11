const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function makeHarness(previewResponses) {
  const work = {
    innerHTML: "<p>Initial</p>",
    querySelectorAll() {
      return [];
    },
  };
  let downloadBound = false;
  const context = {
    document: {
      getElementById(id) {
        if (id === "work") return work;
        if (id === "previewDownloadButton") {
          return {
            addEventListener(type) {
              if (type === "click") downloadBound = true;
            },
          };
        }
        return null;
      },
      querySelector() {
        return null;
      },
      addEventListener() {},
    },
    window: {},
    previewReturnHtml: null,
    currentSubmission: null,
    selection: null,
    loadCurrentUser() {},
    E: escapeHtml,
    J(value) {
      return escapeHtml(JSON.stringify(value ?? ""));
    },
    async fetchJson(url) {
      return previewResponses(url);
    },
  };
  vm.createContext(context);
  vm.runInContext(fs.readFileSync("static/js/submissions.js", "utf8"), context);
  return {context, work, isDownloadBound: () => downloadBound};
}

(async () => {
  // 1. Submission actions use the same short labels for every file type.
  {
    const {context} = makeHarness(() => ({}));
    const actions = context.submissionActionButtons("SUB-1");
    assert.match(actions, />Preview<\/button>/);
    assert.match(actions, />Download<\/button>/);
  }

  // 2. Image preview renders inline image without Show Data Analysis
  {
    const {context, work, isDownloadBound} = makeHarness(() => ({
      fileName: "photo.png",
      previewType: "image",
      analysisSupported: false,
      inlineUrl: "/api/submissions/SUB-IMG/preview/file",
    }));
    await context.openPreview("SUB-IMG");
    assert.match(work.innerHTML, /File Preview: photo\.png/);
    assert.match(work.innerHTML, /<img class="file-preview-image" src="\/api\/submissions\/SUB-IMG\/preview\/file"/);
    assert.doesNotMatch(work.innerHTML, /Show Data Analysis/);
    assert.match(work.innerHTML, /id="previewDownloadButton">Download<\/button>/);
    assert.ok(isDownloadBound());
  }

  // 3. PDF preview renders iframe and Open PDF in New Tab
  {
    const {context, work} = makeHarness(() => ({
      fileName: "spec.pdf",
      previewType: "pdf",
      analysisSupported: false,
      inlineUrl: "/api/submissions/SUB-PDF/preview/file",
    }));
    await context.openPreview("SUB-PDF");
    assert.match(work.innerHTML, /<iframe class="file-preview-pdf" src="\/api\/submissions\/SUB-PDF\/preview\/file"/);
    assert.match(work.innerHTML, /Open PDF in New Tab/);
    assert.doesNotMatch(work.innerHTML, /Show Data Analysis/);
  }

  // 4. CSV & TXT previews HTML-escape cell/text payloads
  {
    const {context, work} = makeHarness(() => ({
      fileName: "log.csv",
      previewType: "csv",
      analysisSupported: false,
      rows: [["header"], ["<img src=x onerror=alert(1)>"]],
      truncated: true,
    }));
    await context.openPreview("SUB-CSV");
    assert.doesNotMatch(work.innerHTML, /<img src=x/);
    assert.match(work.innerHTML, /&lt;img src=x onerror=alert\(1\)&gt;/);
    assert.match(work.innerHTML, /Preview truncated/);
  }
  {
    const {context, work} = makeHarness(() => ({
      fileName: "notes.txt",
      previewType: "text",
      analysisSupported: false,
      text: "<script>alert(1)</script>",
      truncated: false,
    }));
    await context.openPreview("SUB-TXT");
    assert.doesNotMatch(work.innerHTML, /<script>/);
    assert.match(work.innerHTML, /&lt;script&gt;alert\(1\)&lt;\/script&gt;/);
  }

  // 5. Download-only fallback for .docx/.ppt etc.
  {
    const {context, work} = makeHarness(() => ({
      fileName: "summary.docx",
      previewType: "download_only",
      analysisSupported: false,
      message: "Preview is not supported for this file format. Download the original file to view it.",
    }));
    await context.openPreview("SUB-DOCX");
    assert.match(work.innerHTML, /Preview is not supported for this file format/);
    assert.match(work.innerHTML, /id="previewDownloadButton">Download<\/button>/);
    assert.doesNotMatch(work.innerHTML, /Show Data Analysis/);
  }

  console.log("Multi-file preview UI tests passed.");
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
