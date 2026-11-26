const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

const work = {
  innerHTML: "request details",
  querySelectorAll() {
    return [];
  },
};
const context = {
  document: {
    getElementById(id) {
      if (id === "work") return work;
      if (id === "previewDownloadButton") {
        return {addEventListener() {}};
      }
      return null;
    },
    addEventListener() {},
    querySelector() {
      return null;
    },
  },
  window: {},
  previewReturnHtml: null,
  currentSubmission: null,
  selection: null,
  loadCurrentUser() {},
  E(value) {
    return String(value ?? "").replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;").replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;").replaceAll("'", "&#39;");
  },
  J(value) {
    return context.E(JSON.stringify(value ?? ""));
  },
  async fetchJson(url) {
    context.previewUrl = url;
    return {
      fileName: "report.xlsx",
      sheetName: "Images",
      sheets: ["Measurements", "Images"],
      startRow: 1,
      columnLabels: ["A", "B"],
      rows: [["", ""], ["", ""], ["Photo", ""]],
      images: [{index: 0, row: 3, column: 2}],
    };
  },
};

vm.createContext(context);
vm.runInContext(fs.readFileSync("static/js/submissions.js", "utf8"), context);

(async () => {
  await context.openPreview("SUB/1", "Images");
  assert.equal(context.previewUrl, "/api/submissions/SUB/1/preview?sheet=Images");
  const imagePosition = work.innerHTML.indexOf('src="/api/submissions/SUB%2F1/preview/images/0?sheet=Images"');
  const tableBody = work.innerHTML.slice(work.innerHTML.indexOf("<tbody>"));
  const rows = [...tableBody.matchAll(/<tr>[\s\S]*?<\/tr>/g)];
  const targetRow = rows[2]?.[0] || "";
  assert.notEqual(imagePosition, -1);
  assert.ok(targetRow.indexOf("Photo") < targetRow.indexOf('<img class="workbook-cell-image"'));
  assert.doesNotMatch(work.innerHTML, /workbook-image-gallery/);
  assert.doesNotMatch(work.innerHTML, /No populated data rows/);
  console.log("Workbook image sheets render embedded images in preview.");
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
