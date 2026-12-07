const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

// 1. Test Chipping summary UI + XSS escaping in analysis.js
const previewEl = {innerHTML: ""};
const analysisCtx = {
  role: "owner",
  currentQcTool: "histogram",
  currentAnalysisGroupAxis: "0",
  currentAnalysisZoomScale: 1,
  currentAnalysisData: {
    requestId: "REQ-1",
    submission: {version: 1, fileName: "chip.xlsx", uploadedBy: "Op", uploadedAt: "2026-01-01T00:00:00Z"},
    warnings: [],
    chippingSummary: {
      sheetName: "KG66Z1DX-08",
      detectedProfile: "CHIPPING_BACKSIDE_LENGTH",
      detectedProfileLabel: "Chipping Extended (Backside: Thickness & Length)",
      expectedProfileLabel: "Chipping Extended (Backside: Thickness & Length)",
      overallVerdict: "FAIL",
      highlights: {
        topSide: {max: 5.74, maxChannel: "CH1", maxSampleNo: 18, ch1Max: 5.74, ch1MaxSampleNo: 18, ch2Max: 4.55, ch2MaxSampleNo: 12, usl: 25, unit: "um", specSource: "REQUEST_SPEC", verdict: "PASS"},
        backSide: {max: 6.94, maxChannel: "CH2", maxSampleNo: 19, ch1Max: 4.31, ch1MaxSampleNo: 5, ch2Max: 6.94, ch2MaxSampleNo: 19, usl: 125, unit: "um", specSource: "FORM_SPEC", verdict: "PASS"},
        backSideLength: {max: 70.61, maxChannel: "CH1", maxSampleNo: 13, ch1Max: 70.61, ch1MaxSampleNo: 13, ch2Max: 67.02, ch2MaxSampleNo: 4, usl: 60, unit: "um", specSource: "REQUEST_SPEC", verdict: "FAIL"},
        wallSide: {max: 5.74, maxChannel: "CH2", maxSampleNo: 20, ch1Max: 4.31, ch1MaxSampleNo: 8, ch2Max: 5.74, ch2MaxSampleNo: 20, usl: 125, unit: "um", specSource: "FORM_SPEC", verdict: "PASS"},
      },
      metrics: [
        {key: "TOP_SIDE_CHIPPING", dataName: "Top Side Chipping", ch1: {max: 5.74, maxSampleNo: 18}, ch2: {max: 4.55, maxSampleNo: 12}, overall: {max: 5.74, maxChannel: "CH1", maxSampleNo: 18, ave: 2.1, std: 1.0, count: 60}, usl: 25, outOfSpec: 0, verdict: "PASS"},
      ],
      formMetadata: {
        bladeThickness: {key: "bladeThickness", label: "Blade Thickness", value: 55, limit: 27.5},
      },
      photos: [
        {label: "<img src=x onerror=alert(1)>", imageUrl: "/api/submissions/SUB-1/preview/images/0?sheet=PHOTO"},
        {label: "Evil", imageUrl: "javascript:alert(1)"},
      ],
    },
    sheets: [
      {
        name: "KG66Z1DX-08",
        columns: [
          {header: "TOP_SIDE_CHIPPING", dataCode: "TOP_SIDE_CHIPPING", dataName: "Top Side Chipping", unit: "um", values: [1.91, 5.74], xAxes: [{column: "CHANNEL", level: 1}], xHierarchyValues: [["CH1"], ["CH1"]], lsl: null, target: null, usl: 25, outOfSpec: 0},
        ],
      },
    ],
  },
  document: {
    getElementById(id) { return id === "previewAnalysisContent" ? previewEl : null; },
  },
  escapeHtml(v) {
    return String(v ?? "").replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;").replaceAll('"', "&quot;").replaceAll("'", "&#039;");
  },
  J: JSON.stringify,
};
vm.createContext(analysisCtx);
vm.runInContext(fs.readFileSync("static/js/analysis.js", "utf8"), analysisCtx);
analysisCtx.renderAnalysisTab("");
assert.match(previewEl.innerHTML, /Chipping Fixed-Form Analysis/);
assert.match(previewEl.innerHTML, /Highest Top Side Chipping/);
assert.match(previewEl.innerHTML, /Highest Back Side Chipping \(Thickness\)/);
assert.match(previewEl.innerHTML, /Highest Back Side Chipping \(Length\)/);
assert.match(previewEl.innerHTML, /verdict-badge--fail">FAIL/);
assert.match(previewEl.innerHTML, /70\.61/);
assert.match(previewEl.innerHTML, /\/api\/submissions\/SUB-1\/preview\/images\/0\?sheet=PHOTO/);
assert.doesNotMatch(previewEl.innerHTML, /javascript:alert/);
assert.doesNotMatch(previewEl.innerHTML, /<img src=x onerror/);

console.log("Chipping analysis UI & XSS guards passed.");
