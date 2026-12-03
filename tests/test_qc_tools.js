const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

const context = {
  escapeHtml(value) {
    return String(value ?? "").replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;").replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;").replaceAll("'", "&#39;");
  },
  currentAnalysisGroupAxis: "0",
  currentAnalysisZoomScale: 1,
};
vm.createContext(context);
vm.runInContext(fs.readFileSync("static/js/analysis.js", "utf8"), context);

const firstColumn = {
  header: "Result",
  dataName: "Result",
  values: [2, 4, 6],
  lsl: 0,
  target: 4,
  usl: 8,
  xAxes: [{column: "Lot", level: 1}],
  xHierarchyValues: [["A"], ["B"], ["A"]],
};
const secondColumn = {
  header: "Temperature",
  values: [12, 16, 20],
};
const sheet = {columns: [firstColumn, secondColumn]};

assert.deepEqual(
  Array.from(context.qcToolOptions(sheet, firstColumn), option => option.id),
  ["trend", "histogram", "boxplot", "capability", "pareto", "control"],
);
assert.equal(context.qcToolOptions({columns: [firstColumn]}, {
  ...firstColumn,
  lsl: null,
  usl: null,
}).find(option => option.id === "capability").disabled, true);
const renderedAnalysis = context.renderSelectedAnalysis(sheet, firstColumn, "histogram", 0);
for (const label of [
  "Trend Chart",
  "Histogram",
  "Box Plot",
  "Capability",
  "Pareto",
  "Control Chart",
]) {
  assert.ok(renderedAnalysis.includes(label), `Missing QC tool option: ${label}`);
}
for (const toolId of ["trend", "histogram", "boxplot", "capability", "pareto", "control"]) {
  const analysis = context.renderSelectedAnalysis(sheet, firstColumn, toolId, 0);
  assert.match(analysis, /class="analysis-chart-shell"/, `${toolId} chart should have zoom controls`);
  assert.match(analysis, /aria-label="Zoom X in"/, `${toolId} chart should have an accessible X-axis zoom control`);
  assert.match(analysis, /style="width:100%;height:auto"/, `${toolId} chart should fit the viewport at 100%`);
  assert.doesNotMatch(analysis, /<g transform=/, `${toolId} should not stretch the entire chart frame`);
}

const histogram = context.histogramSvg([5, 5, 5], firstColumn);
assert.match(histogram, /class="histogram-bar"/);
assert.match(histogram, /n=3/);
assert.match(context.histogramSvg([2, 4, 6], firstColumn), /n=3/);
assert.match(context.histogramSvg([2, 4, 6], firstColumn), /style="width:840px;height:390px"/);

const trendBase = context.trendSvg(firstColumn.values, firstColumn.xAxes, firstColumn, 1);
const trendZoom = context.trendSvg(firstColumn.values, firstColumn.xAxes, firstColumn, 2);
assert.match(trendBase, /Measurement distribution|Result/);
const trendPoints = svg => [...svg.matchAll(/class="trend-point" cx="([^"]+)" cy="([^"]+)"/g)];
assert.ok(trendPoints(trendBase).length > 1, "Trend chart should render all measurement points.");
assert.equal(
  Number(trendPoints(trendZoom)[1][1]) - Number(trendPoints(trendZoom)[0][1]),
  (Number(trendPoints(trendBase)[1][1]) - Number(trendPoints(trendBase)[0][1])) * 2,
  "Trend zoom should double spacing between data points.",
);
assert.equal(trendPoints(trendZoom)[0][2], trendPoints(trendBase)[0][2], "Trend zoom should not change Y positions.");
assert.match(trendZoom, /x1="94" y1="408" x2="1666" y2="408"/, "Trend zoom should expand the chart axis with the data.");
const largeColumn = {
  ...firstColumn,
  values: Array.from({length: 500}, (_, index) => index),
  xHierarchyValues: Array.from({length: 500}, (_, index) => [`Lot ${index + 1}`]),
};
const largeTrend = context.trendSvg(largeColumn.values, largeColumn.xAxes, largeColumn);
assert.match(largeTrend, /viewBox="0 0 1000 /, "Large charts should use a bounded width so they fit the viewport.");
assert.equal(trendPoints(largeTrend).length, 500, "Large charts should retain every measurement point.");
assert.ok(
  (largeTrend.match(/class="trend-x-tick"/g) || []).length <= 21,
  "Large trend charts should thin X-axis labels to avoid overlap.",
);
const zoomedTrendViewport = context.analysisChartViewport(trendZoom);
assert.match(zoomedTrendViewport, /style="width:178\.6%;height:auto"/, "Zoom should expand the SVG content within the fixed viewport.");
assert.doesNotMatch(zoomedTrendViewport, /<g transform=/, "Zoom should not scale the chart frame.");
assert.match(zoomedTrendViewport, /viewBox="0 0 1786 502"/, "Zoom should expand the data coordinate range to enable horizontal scrolling.");
assert.match(context.boxPlotSvg(firstColumn.values, firstColumn, 0), /Box plot by Lot/);
assert.match(context.boxPlotSvg(firstColumn.values, firstColumn, 0), /box-median/);
const boxPlotBase = context.boxPlotSvg(firstColumn.values, firstColumn, 0, 1);
const boxPlotZoom = context.boxPlotSvg(firstColumn.values, firstColumn, 0, 2);
const boxCenters = svg => [...svg.matchAll(/class="box-median" x1="([^"]+)"/g)].map(match => Number(match[1]));
assert.equal(boxCenters(boxPlotZoom)[1] - boxCenters(boxPlotZoom)[0], (boxCenters(boxPlotBase)[1] - boxCenters(boxPlotBase)[0]) * 2, "Box plot zoom should double category spacing.");
const capability = context.renderCapabilityAnalysis(firstColumn.values, firstColumn);
assert.match(capability, /<span>Cp<\/span><strong>0\.667<\/strong>/);
assert.match(capability, /<span>Cpk<\/span><strong>0\.667<\/strong>/);
assert.match(capability, /capability-svg/);
const capabilityBase = context.capabilitySvg(firstColumn.values, firstColumn, context.calculateCapability(firstColumn.values, firstColumn));
assert.match(capabilityBase, /style="width:1000px;height:420px"/);
const capabilityZoom = context.capabilitySvg(firstColumn.values, firstColumn, context.calculateCapability(firstColumn.values, firstColumn), 2);
const capabilityTicks = svg => [...svg.matchAll(/class="trend-grid" x1="([^"]+)"/g)].map(match => Number(match[1]));
assert.notEqual(capabilityTicks(capabilityZoom)[1], capabilityTicks(capabilityBase)[1], "Capability zoom should increase X tick spacing.");
assert.match(capabilityZoom, /x1="76" y1="350" x2="1704" y2="350"/, "Capability zoom should expand the data axis.");

const pareto = context.paretoSvg(firstColumn.values, firstColumn, 0);
assert.match(pareto, /Pareto by Lot/);
assert.match(pareto, /A: 2 observations/);
assert.match(pareto, /B: 1 observations/);
assert.match(pareto, /style="width:900px;height:440px"/);
assert.match(pareto, /Observations by Lot · 3 total/);
const paretoZoom = context.paretoSvg(firstColumn.values, firstColumn, 0, 2);
const paretoCenters = svg => [...svg.matchAll(/class="pareto-bar" x="([^"]+)"/g)].map(match => Number(match[1]));
assert.equal(paretoCenters(paretoZoom)[1] - paretoCenters(paretoZoom)[0], (paretoCenters(pareto)[1] - paretoCenters(pareto)[0]) * 2, "Pareto zoom should double category spacing.");
const controlBase = context.controlChartSvg([2, 4, 3, 5], firstColumn, 1);
const controlPoints = svg => [...svg.matchAll(/class="control-point[^"]*" cx="([^"]+)" cy="([^"]+)"/g)];
assert.ok(controlPoints(controlBase).length > 1, "Control chart should render sample points.");
const controlZoom = context.controlChartSvg([2, 4, 3, 5], firstColumn, 2);
assert.equal(Number(controlPoints(controlZoom)[1][1]) - Number(controlPoints(controlZoom)[0][1]), (Number(controlPoints(controlBase)[1][1]) - Number(controlPoints(controlBase)[0][1])) * 2, "Control chart zoom should double sample spacing.");
assert.equal(controlPoints(controlZoom)[0][2], controlPoints(controlBase)[0][2], "Control chart zoom should not change Y positions.");
const histogramBase = context.histogramSvg([2, 4, 6], firstColumn, 1);
const histogramZoom = context.histogramSvg([2, 4, 6], firstColumn, 2);
const histogramBars = svg => [...svg.matchAll(/class="histogram-bar" x="([^"]+)"[^>]*width="([^"]+)"/g)];
assert.notEqual(histogramBars(histogramZoom)[0][1], histogramBars(histogramBase)[0][1], "Histogram zoom should change bar positions.");
assert.match(histogramZoom, /x1="76" y1="326" x2="1556" y2="326"/, "Histogram zoom should expand its chart axis with the bins.");

let wheelHandler;
const selectedParameter = {value: "0"};
context.document = {
  addEventListener(type, handler, options) {
    if (type === "wheel") {
      wheelHandler = handler;
      assert.equal(options.passive, false);
    }
  },
  getElementById(id) {
    if (id === "analysisParameter") return selectedParameter;
    if (id === "previewAnalysisContent") return {innerHTML: ""};
    return null;
  },
};
context.currentAnalysisData = {sheets: []};
vm.runInContext(fs.readFileSync("static/js/analysis.js", "utf8"), context);
let prevented = false;
const wheelViewport = {getBoundingClientRect: () => ({left: 0, width: 100})};
context.zoomAnalysisChartWithWheel({
  target: {closest: selector => selector === ".analysis-chart-viewport" ? wheelViewport : null},
  clientX: 50,
  deltaY: -10,
  preventDefault() {
    prevented = true;
  },
});
assert.equal(context.currentAnalysisZoomScale, 1.25);
assert.equal(prevented, true);
context.zoomAnalysisChartWithWheel({
  target: {closest: () => null},
  deltaY: -10,
  preventDefault() {
    throw new Error("Wheel outside chart should continue scrolling the page.");
  },
});
context.zoomAnalysisChartWithWheel({
  target: {closest: () => wheelViewport},
  clientX: 50,
  deltaY: 10,
  preventDefault() {},
});
assert.equal(context.currentAnalysisZoomScale, 1);

const statsBlockMatch = renderedAnalysis.match(/<div class="analysis-stats">([\s\S]*?)<\/div>\s*<div class="actions">/);
assert.ok(statsBlockMatch, "renderSelectedAnalysis should include .analysis-stats");
assert.deepEqual(
  [...statsBlockMatch[1].matchAll(/<span>([^<]+)<\/span><strong>([^<]+)<\/strong>/g)]
    .map(([, label, value]) => [label, value]),
  [
    ["Samples", "3"],
    ["Min", "2"],
    ["Max", "6"],
    ["Ave", "4.0000"],
    ["Std", "2.0000"],
    ["Ppk", "0.667"],
  ],
);

const oneSidedUslAnalysis = context.renderSelectedAnalysis(
  sheet,
  {...firstColumn, lsl: null, usl: 22},
  "trend",
  0,
);
assert.match(oneSidedUslAnalysis, /<span>Min<\/span><strong>2<\/strong>/);
assert.match(oneSidedUslAnalysis, /<span>Max<\/span><strong>6<\/strong>/);
assert.match(oneSidedUslAnalysis, /<span>Ave<\/span><strong>4\.0000<\/strong>/);
assert.match(oneSidedUslAnalysis, /<span>Std<\/span><strong>2\.0000<\/strong>/);
assert.match(oneSidedUslAnalysis, /<span>Ppk<\/span><strong>3\.000<\/strong>/);

const oneSidedLslStats = context.calculateSummaryStats([2, 4, 6], {lsl: 0, usl: null});
assert.equal(oneSidedLslStats.ppk.toFixed(3), "0.667");

const noSpecAnalysis = context.renderSelectedAnalysis(sheet, secondColumn, "histogram", 1);
assert.match(noSpecAnalysis, /<span>Std<\/span><strong>4\.0000<\/strong>/);
assert.match(noSpecAnalysis, /<span>Ppk<\/span><strong>-<\/strong>/);

const singleSampleStats = context.calculateSummaryStats([10], {lsl: 0, usl: 20});
assert.equal(singleSampleStats.min, 10);
assert.equal(singleSampleStats.max, 10);
assert.equal(singleSampleStats.ave, 10);
assert.equal(singleSampleStats.std, null);
assert.equal(singleSampleStats.ppk, null);

const zeroVarianceStats = context.calculateSummaryStats([5, 5, 5], {lsl: 0, usl: 10});
assert.equal(zeroVarianceStats.std, 0);
assert.equal(zeroVarianceStats.ppk, null);

const invertedLimitsStats = context.calculateSummaryStats([2, 4, 6], {lsl: 10, usl: 5});
assert.equal(invertedLimitsStats.ppk, null);

const oneSidedCapability = context.calculateCapability([2, 4, 6], {lsl: null, usl: 10});
assert.ok(oneSidedCapability, "One-sided USL capability should compute Cpu/Cpk without fabricating LSL=0.");
assert.equal(oneSidedCapability.cp, null);
assert.equal(oneSidedCapability.cpl, null);
assert.ok(Number.isFinite(oneSidedCapability.cpu));
assert.equal(oneSidedCapability.cpk, oneSidedCapability.cpu);
const oneSidedCapHtml = context.renderCapabilityAnalysis([2, 4, 6], {header: "Val", lsl: null, usl: 10});
assert.match(oneSidedCapHtml, /<span>Cp<\/span><strong>-<\/strong>/);
assert.match(oneSidedCapHtml, /<span>Cpl<\/span><strong>-<\/strong>/);
assert.doesNotMatch(oneSidedCapHtml, /LSL 0/);

const blankTargetTrend = context.trendSvg([2, 4, 6], [], {header: "Val", lsl: null, target: "", usl: 10});
assert.doesNotMatch(blankTargetTrend, /Target\s+0/);

console.log("Available QC tool options and data renderers behave as expected.");
