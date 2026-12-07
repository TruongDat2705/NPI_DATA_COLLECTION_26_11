async function analyzeSubmission(submissionId) {
  await openPreview(submissionId, "", true);
}

async function loadPreviewAnalysis(submissionId) {
  try {
    const data = await fetchJson(`/api/submissions/${encodeURIComponent(submissionId)}/analysis`, {cache: "no-store"});
    if (window.previewAnalysisSubmissionId !== submissionId) return;
    currentAnalysisData = data;
    currentQcTool = "histogram";
    currentAnalysisGroupAxis = "0";
    currentAnalysisZoomScale = 1;
    renderAnalysisTab();
  } catch (error) {
    if (window.previewAnalysisSubmissionId !== submissionId) return;
    window.previewAnalysisSubmissionId = null;
    const content = document.getElementById("previewAnalysisContent");
    if (content) {
      content.innerHTML = `
        <div class="system-message">
          ${escapeHtml(error.message)}
          <button type="button" onclick="retryPreviewAnalysis(${J(submissionId)})">Retry</button>
        </div>
      `;
    }
  }
}

function _formatChippingNumber(value, digits = 2) {
  if (value === null || value === undefined || value === "") return "-";
  const num = Number(value);
  return Number.isFinite(num) ? num.toFixed(digits) : escapeHtml(value);
}

function _chippingVerdictBadge(verdict) {
  const code = String(verdict || "NO_SPEC").toUpperCase();
  const cls = code === "PASS"
    ? "verdict-badge verdict-badge--pass"
    : code === "FAIL"
      ? "verdict-badge verdict-badge--fail"
      : "verdict-badge verdict-badge--none";
  const label = code === "NO_SPEC" ? "NO SPEC" : code;
  return `<span class="${cls}">${escapeHtml(label)}</span>`;
}

function renderChippingSummaryPanel(summary) {
  if (!summary) return "";
  const h = summary.highlights || {};
  const highlightCards = [
    ["Highest Top Side Chipping", h.topSide],
    ["Highest Back Side Chipping (Thickness)", h.backSide],
    h.backSideLength ? ["Highest Back Side Chipping (Length)", h.backSideLength] : null,
    h.wallSide ? ["Highest Side Wall Chipping", h.wallSide] : null,
  ].filter(Boolean);

  const metrics = Array.isArray(summary.metrics) ? summary.metrics : [];
  const metadataList = Object.values(summary.formMetadata || {});
  const photos = (Array.isArray(summary.photos) ? summary.photos : []).filter(
    photo => String(photo.imageUrl || "").startsWith("/api/submissions/")
  );

  return `
    <section class="panel chipping-summary-panel" aria-label="Chipping Summary">
      <div class="chipping-summary-header">
        <div>
          <h4 style="margin:0">Chipping Fixed-Form Analysis (${escapeHtml(summary.sheetName || "Chipping")})</h4>
          <small class="muted">
            Detected form: <b>${escapeHtml(summary.detectedProfileLabel || summary.detectedProfile || "-")}</b>
            ${summary.expectedProfileLabel ? ` · Expected: <b>${escapeHtml(summary.expectedProfileLabel)}</b>` : ""}
          </small>
        </div>
        <div class="chipping-overall-verdict">
          <span class="muted">Overall Spec Verdict:</span>
          ${_chippingVerdictBadge(summary.overallVerdict)}
        </div>
      </div>

      ${highlightCards.length ? `
        <div class="chipping-highlight-grid">
          ${highlightCards.map(([title, item]) => item ? `
            <article class="chipping-highlight-card">
              <div class="chipping-highlight-top">
                <span class="muted">${escapeHtml(title)}</span>
                ${_chippingVerdictBadge(item.verdict)}
              </div>
              <div class="chipping-highlight-value">
                <strong>${_formatChippingNumber(item.max, 2)}</strong>
                <span>${escapeHtml(item.unit || "um")}</span>
                <small class="muted">${escapeHtml(item.maxChannel || "-")} · No. ${escapeHtml(item.maxSampleNo ?? "-")}</small>
              </div>
              <div class="chipping-highlight-sub">
                <span>CH1 Max: <b>${_formatChippingNumber(item.ch1Max, 2)}</b> (No. ${escapeHtml(item.ch1MaxSampleNo ?? "-")})</span>
                <span>CH2 Max: <b>${_formatChippingNumber(item.ch2Max, 2)}</b> (No. ${escapeHtml(item.ch2MaxSampleNo ?? "-")})</span>
                <span>Spec USL: <b>${item.usl !== null && item.usl !== undefined ? `${_formatChippingNumber(item.usl, 2)} ${escapeHtml(item.unit || "")}` : "-"}</b>${item.specSource === "FORM_SPEC" ? " (Form)" : item.specSource === "REQUEST_SPEC" ? " (Request)" : ""}</span>
              </div>
            </article>
          ` : "").join("")}
        </div>
      ` : ""}

      ${metrics.length ? `
        <div class="wrap" style="margin-top:12px">
          <table>
            <thead>
              <tr>
                <th>Metric</th>
                <th>CH1 Max (No.)</th>
                <th>CH2 Max (No.)</th>
                <th>Overall Max (No.)</th>
                <th>Ave</th>
                <th>Std</th>
                <th>USL</th>
                <th>Out of Spec</th>
                <th>Result</th>
              </tr>
            </thead>
            <tbody>
              ${metrics.map(m => `
                <tr>
                  <td><b>${escapeHtml(m.dataName || m.key)}</b></td>
                  <td>${_formatChippingNumber(m.ch1?.max, 2)} (No. ${escapeHtml(m.ch1?.maxSampleNo ?? "-")})</td>
                  <td>${_formatChippingNumber(m.ch2?.max, 2)} (No. ${escapeHtml(m.ch2?.maxSampleNo ?? "-")})</td>
                  <td><b>${_formatChippingNumber(m.overall?.max, 2)}</b> (${escapeHtml(m.overall?.maxChannel || "-")} · No. ${escapeHtml(m.overall?.maxSampleNo ?? "-")})</td>
                  <td>${_formatChippingNumber(m.overall?.ave, 3)}</td>
                  <td>${_formatChippingNumber(m.overall?.std, 3)}</td>
                  <td>${m.usl !== null && m.usl !== undefined ? _formatChippingNumber(m.usl, 2) : "-"}</td>
                  <td>${escapeHtml(m.outOfSpec ?? 0)} / ${escapeHtml(m.overall?.count ?? 0)}</td>
                  <td>${_chippingVerdictBadge(m.verdict)}</td>
                </tr>
              `).join("")}
            </tbody>
          </table>
        </div>
      ` : ""}

      ${metadataList.length ? `
        <details class="analysis-details">
          <summary>Form Metadata &amp; Dimensions (${metadataList.length})</summary>
          <div class="analysis-summary">
            ${metadataList.map(meta => `
              <div>
                <span>${escapeHtml(meta.label || meta.key)}</span>
                <strong>${escapeHtml(meta.value === "" ? "-" : meta.value)}${meta.limit !== null && meta.limit !== undefined ? ` (Limit: ${_formatChippingNumber(meta.limit, 2)})` : ""}</strong>
              </div>
            `).join("")}
          </div>
        </details>
      ` : ""}

      ${photos.length ? `
        <details class="analysis-details" open>
          <summary>Inspection Photos (${photos.length})</summary>
          <div class="chipping-photo-grid">
            ${photos.map(photo => `
              <figure class="chipping-photo-card">
                <figcaption>${escapeHtml(photo.label || photo.category || "Photo")}</figcaption>
                <img src="${escapeHtml(photo.imageUrl)}" alt="${escapeHtml(photo.label || "Chipping inspection photo")}" loading="lazy">
              </figure>
            `).join("")}
          </div>
        </details>
      ` : ""}
    </section>
  `;
}

function renderAnalysisTab(selectedIndex = "") {
  const columns = (currentAnalysisData?.sheets || []).flatMap(sheet =>
    (sheet.columns || []).map(column => ({sheet, column}))
  );
  const content = document.getElementById("previewAnalysisContent");
  if (!columns.length && !currentAnalysisData?.chippingSummary) {
    content.innerHTML = `
      <h3>Data Analysis</h3>
      <div class="empty">No Y-column parameters with data were found.</div>
    `;
    return;
  }

  const options = columns.map(({sheet, column}, index) => `
    <option value="${index}" ${String(index) === String(selectedIndex) ? "selected" : ""}>
      ${escapeHtml(sheet.name)} — ${escapeHtml(column.dataName || column.header)}${column.dataCode ? ` (${escapeHtml(column.dataCode)})` : ""}
    </option>
  `).join("");
  const selection = selectedIndex === "" ? null : columns[Number(selectedIndex)];
  if (selection && !qcToolOptions(selection.sheet, selection.column).some(option =>
    option.id === currentQcTool && !option.disabled
  )) {
    currentQcTool = "histogram";
  }
  content.innerHTML = `
    <h3>Data Analysis</h3>
    <div class="analysis-source">
      Request ${escapeHtml(currentAnalysisData.requestId || "-")}
      · Version ${escapeHtml(currentAnalysisData.submission?.version ?? "-")}
      · ${escapeHtml(currentAnalysisData.submission?.fileName || "-")}
      · Uploaded by ${escapeHtml(currentAnalysisData.submission?.uploadedBy || "-")}
      · ${escapeHtml(formatAnalysisTimestamp(currentAnalysisData.submission?.uploadedAt))}
    </div>
    ${currentAnalysisData.warnings?.length ? `<div class="system-message">${currentAnalysisData.warnings.map(escapeHtml).join("<br>")}</div>` : ""}
    ${renderChippingSummaryPanel(currentAnalysisData?.chippingSummary)}
    <div class="analysis-controls">
      <label for="analysisParameter">Y-column parameter</label>
      <select id="analysisParameter" onchange="selectAnalysisParameter(this.value)">
        <option value="">Select a parameter to observe</option>
        ${options}
      </select>
    </div>
    ${selection ? renderSelectedAnalysis(selection.sheet, selection.column, currentQcTool, Number(selectedIndex)) : '<div class="empty">Choose a Y-column parameter to view.</div>'}
  `;
}

function formatAnalysisTimestamp(value) {
  if (!value) return "-";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? String(value) : date.toLocaleString();
}

function selectAnalysisParameter(index) {
  currentAnalysisZoomScale = 1;
  renderAnalysisTab(index);
}

function setQcTool(toolId) {
  currentAnalysisZoomScale = 1;
  currentQcTool = toolId;
  const parameter = document.getElementById("analysisParameter");
  renderAnalysisTab(parameter?.value || "");
}

function setAnalysisGroupAxis(axisIndex) {
  currentAnalysisZoomScale = 1;
  currentAnalysisGroupAxis = axisIndex;
  const parameter = document.getElementById("analysisParameter");
  renderAnalysisTab(parameter?.value || "");
}

function qcToolOptions(sheet, column) {
  const values = (column.values || []).filter(value => Number.isFinite(Number(value)));
  const axes = column.xAxes || [];
  return [
    {id: "trend", label: "Trend Chart", detail: "Measurements in sample order", disabled: !values.length},
    {id: "histogram", label: "Histogram", detail: "Measurement distribution", disabled: !values.length},
    {id: "boxplot", label: "Box Plot", detail: "Compare grouped distributions", disabled: !axes.length || !values.length},
    {id: "capability", label: "Capability", detail: "Cp / Cpk and distribution", disabled: !calculateCapability(values.map(Number), column)},
    {id: "pareto", label: "Pareto", detail: "Ranked category counts", disabled: !axes.length || !values.length},
    {id: "control", label: "Control Chart", detail: "I-MR process stability", disabled: values.length < 2},
  ];
}

function qcToolUnavailableReason(toolId, sheet, column) {
  const values = (column.values || []).filter(value => Number.isFinite(Number(value)));
  if (["pareto", "boxplot"].includes(toolId) && !(column.xAxes || []).length) {
    return "This QC tool needs at least one X grouping column.";
  }
  if (!values.length) {
    return "This QC tool needs numeric measurements.";
  }
  if (toolId === "control" && values.length < 2) {
    return "Control Chart needs at least two numeric samples.";
  }
  if (toolId === "capability" && !calculateCapability(values.map(Number), column)) {
    return "Capability analysis requires at least two varying measurements and at least one valid specification limit (LSL or USL).";
  }
  return "";
}

function parseSpecLimit(value) {
  if (value === null || value === undefined || value === "") return null;
  const number = Number(value);
  return Number.isFinite(number) ? number : null;
}

function calculateSummaryStats(values, column = {}) {
  const numbers = (Array.isArray(values) ? values : [])
    .filter(value => value !== null && value !== undefined && value !== "")
    .map(Number)
    .filter(Number.isFinite);
  const count = numbers.length;
  if (!count) {
    return {count: 0, min: null, max: null, ave: null, std: null, ppk: null};
  }
  const min = Math.min(...numbers);
  const max = Math.max(...numbers);
  const ave = numbers.reduce((sum, value) => sum + value, 0) / count;
  const std = count >= 2
    ? Math.sqrt(numbers.reduce((sum, value) => sum + (value - ave) ** 2, 0) / (count - 1))
    : null;
  const lsl = parseSpecLimit(column?.lsl);
  const usl = parseSpecLimit(column?.usl);
  let ppk = null;
  if (std !== null && Number.isFinite(std) && std > 0) {
    if (lsl !== null && usl !== null) {
      if (usl > lsl) {
        ppk = Math.min((usl - ave) / (3 * std), (ave - lsl) / (3 * std));
      }
    } else if (usl !== null) {
      ppk = (usl - ave) / (3 * std);
    } else if (lsl !== null) {
      ppk = (ave - lsl) / (3 * std);
    }
  }
  return {count, min, max, ave, std, ppk};
}

function renderSelectedAnalysis(sheet, column, toolId, selectionIndex) {
  const values = column.values || [];
  const numericValues = values
    .filter(value => value !== null && value !== undefined && value !== "")
    .map(Number)
    .filter(Number.isFinite);
  const stats = calculateSummaryStats(numericValues, column);
  const axes = column.xAxes || [];
  const selectedGroupAxis = Math.min(
    Math.max(Number.parseInt(currentAnalysisGroupAxis, 10) || 0, 0),
    Math.max(axes.length - 1, 0)
  );
  const chartOptions = qcToolOptions(sheet, column);
  const groupSelector = ["pareto", "boxplot"].includes(toolId) && axes.length > 0
    ? `
      <label class="analysis-group-control">
        Group by
        <select onchange="setAnalysisGroupAxis(this.value)">
          ${axes.map((axis, index) => `<option value="${index}" ${index === selectedGroupAxis ? "selected" : ""}>X${escapeHtml(axis.level || index + 1)} — ${escapeHtml(axis.column)}</option>`).join("")}
        </select>
      </label>
    `
    : "";
  const rows = values.map((value, index) => {
    const hierarchyValues = column.xHierarchyValues?.[index] || [];
    const hierarchy = axes.length
      ? axes.map((axis, axisIndex) => `
          <td>${escapeHtml(hierarchyValues[axisIndex] ?? "-")}</td>
        `).join("")
      : `<td>${index + 1}</td>`;
    const number = Number(value);
    const lslLimit = parseSpecLimit(column.lsl);
    const uslLimit = parseSpecLimit(column.usl);
    const outOfSpec = (lslLimit !== null && number < lslLimit)
      || (uslLimit !== null && number > uslLimit);
    const specificationStatus = lslLimit === null && uslLimit === null
      ? "No limits"
      : outOfSpec ? "Out of spec" : "In spec";
    return `<tr>${hierarchy}<td>${escapeHtml(value)}</td><td>${specificationStatus}</td></tr>`;
  }).join("");
  const hierarchyHeaders = axes.length
    ? axes.map(axis => `<th>${escapeHtml(axis.column)}${axis.level ? ` (X${escapeHtml(axis.level)})` : ""}</th>`).join("")
    : "<th>Row</th>";
  const formatLimitValue = value => (value === null || value === undefined || value === "" ? "-" : value);
  const info = [
    ["Worksheet", sheet.name],
    ["Data code", column.dataCode || "-"],
    ["Unit", column.unit || "-"],
    ["X hierarchy", axes.map(axis => `${axis.level}: ${axis.column}`).join(" → ") || "-"],
    ["LSL", formatLimitValue(column.lsl)],
    ["Target", formatLimitValue(column.target)],
    ["USL", formatLimitValue(column.usl)],
    ["Out of spec", column.outOfSpec ?? 0],
  ];

  return `
    <section class="analysis-results">
      <h3>${escapeHtml(column.dataName || column.header)}</h3>
      <details class="analysis-details">
        <summary>Parameter details and specification limits</summary>
        <div class="analysis-summary">
          ${info.map(([label, value]) => `<div><span>${escapeHtml(label)}</span><strong>${escapeHtml(value)}</strong></div>`).join("")}
        </div>
      </details>
      <div class="analysis-stats">
        ${[
          ["Samples", stats.count],
          ["Min", stats.min ?? "-"],
          ["Max", stats.max ?? "-"],
          ["Ave", stats.ave === null ? "-" : stats.ave.toFixed(4)],
          ["Std", stats.std === null ? "-" : stats.std.toFixed(4)],
          ["Ppk", stats.ppk === null ? "-" : stats.ppk.toFixed(3)],
        ]
          .map(([label, value]) => `<div><span>${label}</span><strong>${escapeHtml(value)}</strong></div>`).join("")}
      </div>
      <div class="actions">
        <button type="button" onclick="exportAnalysisCsv()">Export CSV</button>
      </div>
      <nav class="analysis-chart-tabs" aria-label="QC tools">
        ${chartOptions.map(option => `
          <button type="button" class="${toolId === option.id ? "on" : ""}" aria-pressed="${toolId === option.id}" ${option.disabled ? "disabled" : ""} title="${option.disabled ? escapeHtml(qcToolUnavailableReason(option.id, sheet, column)) : ""}" onclick="setQcTool('${option.id}')">
            ${option.label} <span>${option.detail}</span>
          </button>
        `).join("")}
      </nav>
      ${groupSelector}
      ${toolId === "trend" ? analysisChartViewport(trendSvg(numericValues, axes, column, currentAnalysisZoomScale))
        : toolId === "histogram" ? analysisChartViewport(histogramSvg(numericValues, column, currentAnalysisZoomScale))
        : toolId === "boxplot" ? analysisChartViewport(boxPlotSvg(numericValues.map(Number), column, selectedGroupAxis, currentAnalysisZoomScale))
        : toolId === "capability" ? renderCapabilityAnalysis(numericValues.map(Number), column, currentAnalysisZoomScale)
        : toolId === "pareto" ? analysisChartViewport(paretoSvg(numericValues, column, selectedGroupAxis, currentAnalysisZoomScale))
        : toolId === "control" ? analysisChartViewport(controlChartSvg(numericValues, column, currentAnalysisZoomScale))
        : ""}
      <details class="analysis-details">
        <summary>Trend data table (${values.length} samples)</summary>
        ${values.length ? `
          <div class="wrap"><table><thead><tr>${hierarchyHeaders}<th>${escapeHtml(column.header)}${column.unit ? ` (${escapeHtml(column.unit)})` : ""}</th><th>Specification status</th></tr></thead>
            <tbody>${rows}</tbody>
          </table></div>
        ` : '<div class="empty">This Y-column has no numeric values to display.</div>'}
      </details>
    </section>
  `;
}

function analysisChartViewport(chartMarkup) {
  if (!chartMarkup.includes("<svg")) return chartMarkup;
  const viewBox = chartMarkup.match(/viewBox="0 0 ([\d.]+) ([\d.]+)"/);
  const baseWidth = chartMarkup.match(/style="width:([\d.]+)px;height:/);
  if (!viewBox || !baseWidth) return chartMarkup;
  const fittedChartMarkup = chartMarkup.replace(
    /style="width:[^;"]+px;height:[^"]+"/,
    `style="width:${Number(viewBox[1]) / Number(baseWidth[1]) * 100}%;height:auto"`,
  );
  return `
    <div class="analysis-chart-shell">
      <div class="analysis-chart-zoom" role="group" aria-label="Chart zoom controls">
        <button type="button" aria-label="Zoom X out" title="Zoom X out" onclick="changeAnalysisDataRange(this, -1)">−</button>
        <output class="analysis-chart-zoom-level" aria-live="polite">${Math.round(currentAnalysisZoomScale * 100)}%</output>
        <button type="button" aria-label="Zoom X in" title="Zoom X in" onclick="changeAnalysisDataRange(this, 1)">+</button>
        <button type="button" onclick="resetAnalysisDataRange(this)">Fit X</button>
        <button type="button" onclick="resetAnalysisDataRange(this)">Reset X</button>
        <span class="analysis-chart-zoom-hint">Scroll over chart to zoom · drag scrollbar to move left/right</span>
      </div>
      <div class="analysis-trend analysis-chart-viewport" data-zoom-scale="${currentAnalysisZoomScale}">${fittedChartMarkup}</div>
    </div>
  `;
}

function zoomAnalysisChartWithWheel(event) {
  const viewport = event.target?.closest?.(".analysis-chart-viewport");
  if (!viewport) return;
  event.preventDefault();
  const bounds = viewport.getBoundingClientRect();
  const anchorRatio = bounds.width
    ? Math.max(0, Math.min(1, (event.clientX - bounds.left) / bounds.width))
    : 0.5;
  changeAnalysisDataRange(null, event.deltaY < 0 ? 1 : -1, anchorRatio);
}

if (typeof document !== "undefined" && typeof document.addEventListener === "function") {
  document.addEventListener("wheel", zoomAnalysisChartWithWheel, {passive: false});
}

function changeAnalysisDataRange(button, direction, anchorRatio = 0.5) {
  const parameter = document.getElementById("analysisParameter");
  if (!parameter?.value) return;
  const oldViewport = document.querySelector?.(".analysis-chart-viewport");
  const oldScrollWidth = oldViewport?.scrollWidth || 0;
  const oldClientWidth = oldViewport?.clientWidth || 0;
  const oldScrollLeft = oldViewport?.scrollLeft || 0;
  currentAnalysisZoomScale = Math.min(
    4,
    Math.max(0.5, currentAnalysisZoomScale * (direction > 0 ? 1.25 : 0.8))
  );
  renderAnalysisTab(parameter.value);
  const newViewport = document.querySelector?.(".analysis-chart-viewport");
  if (newViewport && oldScrollWidth && oldClientWidth) {
    const pointerOffset = anchorRatio * newViewport.clientWidth;
    const contentRatio = (oldScrollLeft + anchorRatio * oldClientWidth) / oldScrollWidth;
    newViewport.scrollLeft = Math.max(0, contentRatio * newViewport.scrollWidth - pointerOffset);
  }
}

function resetAnalysisDataRange(button) {
  const parameter = document.getElementById("analysisParameter");
  if (!parameter?.value) return;
  currentAnalysisZoomScale = 1;
  renderAnalysisTab(parameter.value);
}

function exportAnalysisCsv() {
  const selectedIndex = Number(document.getElementById("analysisParameter")?.value);
  const selection = (currentAnalysisData?.sheets || [])
    .flatMap(sheet => (sheet.columns || []).map(column => ({sheet, column})))
    [selectedIndex];
  const sheet = selection?.sheet;
  const column = selection?.column;
  if (!column) {
    alert("The selected analysis parameter is no longer available.");
    return;
  }
  const numericValues = (column.values || []).filter(value => Number.isFinite(Number(value)));
  const mean = numericValues.length
    ? numericValues.reduce((sum, value) => sum + Number(value), 0) / numericValues.length
    : "";
  const capability = calculateCapability(numericValues, column);
  const metadata = currentAnalysisData.submission || {};
  const axes = column.xAxes || [];
  const fixedHeaders = [
    "Record Type", "Request ID", "Submission ID", "Version", "File Name",
    "Uploaded By", "Uploaded At", "Worksheet", "QC Tool", "Data Code",
    "Parameter", "Unit", "Sample Count", "Mean", "Minimum", "Maximum",
    "LSL", "Target", "USL", "Cp", "Cpk", "Cpu", "Cpl", "Sample Standard Deviation",
  ];
  const headers = [...fixedHeaders, ...axes.map(axis => axis.column), column.header, "Specification Status"];
  const cell = value => {
    if (typeof value === "number" && Number.isFinite(value)) {
      return String(value);
    }
    const text = value == null ? "" : String(value);
    const safeText = /^(?:[\t\r]|[\s]*[=+\-@])/.test(text) ? `'${text}` : text;
    return `"${safeText.replaceAll('"', '""')}"`;
  };
  const summary = [
    "OBSERVATION",
    currentAnalysisData.requestId,
    currentAnalysisData.submissionId,
    metadata.version,
    metadata.fileName,
    metadata.uploadedBy,
    metadata.uploadedAt,
    sheet.name,
    currentQcTool,
    column.dataCode,
    column.dataName || column.header,
    column.unit,
    numericValues.length,
    mean,
    numericValues.length ? Math.min(...numericValues) : "",
    numericValues.length ? Math.max(...numericValues) : "",
    column.lsl,
    column.target,
    column.usl,
    capability?.cp,
    capability?.cpk,
    capability?.cpu,
    capability?.cpl,
    capability?.sigma,
  ];
  const lslLimit = parseSpecLimit(column.lsl);
  const uslLimit = parseSpecLimit(column.usl);
  const rows = [headers, ...numericValues.map((value, index) => {
    const hierarchy = column.xHierarchyValues?.[index] || [];
    const outOfSpec = (lslLimit !== null && value < lslLimit)
      || (uslLimit !== null && value > uslLimit);
    const specStatus = lslLimit === null && uslLimit === null
      ? "No limits"
      : outOfSpec ? "Out of spec" : "In spec";
    return [
      ...summary,
      ...axes.map((_, axisIndex) => hierarchy[axisIndex] ?? ""),
      value,
      specStatus,
    ];
  })];
  const csv = `\uFEFF${rows.map(row => row.map(cell).join(",")).join("\r\n")}`;
  const blobUrl = URL.createObjectURL(new Blob([csv], {type: "text/csv;charset=utf-8"}));
  const link = document.createElement("a");
  const safeRequestId = String(currentAnalysisData.requestId || "request").replaceAll(/[^a-zA-Z0-9_-]/g, "_");
  const safeVersion = String(metadata.version ?? "unknown").replaceAll(/[^a-zA-Z0-9_-]/g, "_");
  const safeDataCode = String(column.dataCode || column.header || "analysis").replaceAll(/[^a-zA-Z0-9_-]/g, "_");
  link.href = blobUrl;
  link.download = `${safeRequestId}-v${safeVersion}-${safeDataCode}.csv`;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(blobUrl);
}

function histogramSvg(values, column, zoomScale = 1) {
  if (!values.length) return '<div class="empty">No numeric measurements are available.</div>';
  const minValue = Math.min(...values);
  const maxValue = Math.max(...values);
  const binCount = Math.min(12, Math.max(1, Math.ceil(Math.log2(values.length) + 1)));
  const range = maxValue - minValue || Math.max(Math.abs(minValue) * 0.1, 1);
  const baseMin = minValue === maxValue ? minValue - range / 2 : minValue;
  const baseMax = minValue === maxValue ? maxValue + range / 2 : maxValue;
  const min = baseMin;
  const max = baseMax;
  const visibleValues = values.filter(value => value >= min && value <= max);
  const counts = Array(binCount).fill(0);
  visibleValues.forEach(value => {
    const index = Math.min(binCount - 1, Math.floor((value - min) / (max - min) * binCount));
    counts[index] += 1;
  });
  const baseWidth = 840;
  const height = 390;
  const margin = {left: 76, right: 24, top: 54, bottom: 64};
  const width = baseWidth + (baseWidth - margin.left - margin.right) * (zoomScale - 1);
  const plotWidth = width - margin.left - margin.right;
  const plotHeight = height - margin.top - margin.bottom;
  const maxCount = Math.max(...counts, 1);
  const barWidth = plotWidth / binCount;
  const bars = counts.map((count, index) => {
    const centerX = margin.left + (index + 0.5) * barWidth;
    const x = centerX - barWidth / 2;
    const barHeight = count / maxCount * plotHeight;
    const start = min + (max - min) * index / binCount;
    const end = min + (max - min) * (index + 1) / binCount;
    return `
      <rect class="histogram-bar" x="${x + 2}" y="${margin.top + plotHeight - barHeight}" width="${Math.max(1, barWidth - 4)}" height="${barHeight}">
        <title>${start.toPrecision(4)}–${end.toPrecision(4)}: ${count} samples</title>
      </rect>
      <text class="trend-x-tick" x="${centerX}" y="${height - margin.bottom + 20}" text-anchor="middle">${start.toPrecision(3)}</text>
      <text class="trend-tick" x="${centerX}" y="${margin.top + plotHeight - barHeight - 6}" text-anchor="middle">${count}</text>
    `;
  }).join("");
  return `
    <svg class="trend-chart qc-chart" style="width:${baseWidth}px;height:${height}px" viewBox="0 0 ${width} ${height}" role="img" aria-label="Histogram for ${escapeHtml(column.dataName || column.header)}">
      <title>Measurement histogram</title>
      <text class="trend-title" x="${margin.left}" y="28">Measurement frequency · n=${visibleValues.length}</text>
      ${Array.from({length: 5}, (_, index) => {
        const count = maxCount * index / 4;
        const y = margin.top + plotHeight - count / maxCount * plotHeight;
        return `<line class="trend-grid" x1="${margin.left}" y1="${y}" x2="${width - margin.right}" y2="${y}"/><text class="trend-tick" x="${margin.left - 10}" y="${y + 4}" text-anchor="end">${count.toFixed(0)}</text>`;
      }).join("")}
      ${bars}
      <line class="trend-axis" x1="${margin.left}" y1="${margin.top + plotHeight}" x2="${width - margin.right}" y2="${margin.top + plotHeight}"/>
      <text class="trend-axis-label" x="${margin.left + plotWidth / 2}" y="${height - 12}" text-anchor="middle">${escapeHtml(column.header)}${column.unit ? ` (${escapeHtml(column.unit)})` : ""}</text>
      <text class="trend-axis-label" transform="translate(20,${margin.top + plotHeight / 2}) rotate(-90)" text-anchor="middle">Frequency</text>
    </svg>
  `;
}

function controlChartSvg(values, column, zoomScale = 1) {
  if (values.length < 2) return '<div class="empty">I-MR requires at least two measurements.</div>';
  const movingRanges = values.slice(1).map((value, index) => Math.abs(value - values[index]));
  const mean = values.reduce((sum, value) => sum + value, 0) / values.length;
  const averageMovingRange = movingRanges.reduce((sum, value) => sum + value, 0) / movingRanges.length;
  if (averageMovingRange === 0) return '<div class="empty">All measurements are identical; the I-MR chart has no measurable variation.</div>';
  const individualsLimits = {
    center: mean,
    upper: mean + 2.66 * averageMovingRange,
    lower: mean - 2.66 * averageMovingRange,
  };
  const rangeLimits = {
    center: averageMovingRange,
    upper: 3.267 * averageMovingRange,
    lower: 0,
  };
  const baseWidth = 1000;
  const height = 650;
  const margin = {left: 82, right: 112, top: 76, bottom: 54};
  const width = baseWidth + (baseWidth - margin.left - margin.right) * (zoomScale - 1);
  const plotWidth = width - margin.left - margin.right;
  const panelHeight = 205;
  const gap = 72;
  const x = index => margin.left + index * plotWidth / Math.max(values.length - 1, 1);
  const panel = (series, stats, top, label, xOffset = 0) => {
    const domainMin = Math.min(...series, stats.lower);
    const domainMax = Math.max(...series, stats.upper);
    const padding = (domainMax - domainMin || 1) * 0.1;
    const min = domainMin - padding;
    const max = domainMax + padding;
    const y = value => top + (max - value) * panelHeight / (max - min);
    const points = series.map((value, index) => `${x(index + xOffset)},${y(value)}`).join(" ");
    const lines = [
      {name: "UCL", value: stats.upper, color: "var(--npi-danger)", dash: "7 5"},
      {name: "Center", value: stats.center, color: "var(--npi-chart-teal)", dash: "3 4"},
      {name: "LCL", value: stats.lower, color: "var(--npi-danger)", dash: "7 5"},
    ];
    const ticks = Array.from({length: 5}, (_, index) => min + (max - min) * index / 4);
    const escapedLabel = escapeHtml(label);
    return `
      <defs><clipPath id="control-panel-clip-${top}"><rect x="${margin.left}" y="${top}" width="${plotWidth + margin.right}" height="${panelHeight}"/></clipPath></defs>
      <text class="trend-title" x="${margin.left}" y="${top - 38}">${escapedLabel}</text>
      ${ticks.map(value => `
        <line class="trend-grid" x1="${margin.left}" y1="${y(value)}" x2="${width - margin.right}" y2="${y(value)}"/>
        <text class="trend-tick" x="${margin.left - 10}" y="${y(value) + 4}" text-anchor="end">${value.toPrecision(4)}</text>
      `).join("")}
      <g clip-path="url(#control-panel-clip-${top})">
        ${lines.map(line => `
          <line x1="${margin.left}" y1="${y(line.value)}" x2="${width - margin.right}" y2="${y(line.value)}" stroke="${line.color}" stroke-width="1.5" stroke-dasharray="${line.dash}"/>
          <text class="trend-reference-label" x="${width - margin.right + 8}" y="${y(line.value) + 4}" fill="${line.color}">${line.name} ${line.value.toPrecision(4)}</text>
        `).join("")}
        <polyline class="trend-series" points="${points}"/>
        ${series.map((value, index) => {
          const outside = value > stats.upper || value < stats.lower;
          return `<circle class="control-point ${outside ? "control-point-out" : ""}" cx="${x(index + xOffset)}" cy="${y(value)}" r="4"><title>${escapedLabel} ${index + 1 + xOffset}: ${value.toPrecision(5)}</title></circle>`;
        }).join("")}
      </g>
      <line class="trend-axis" x1="${margin.left}" y1="${top + panelHeight}" x2="${width - margin.right}" y2="${top + panelHeight}"/>
    `;
  };
  const sampleTicks = values.map((_, index) => {
    const sampleNumber = index + 1;
    if (values.length > 18 && sampleNumber !== 1 && sampleNumber !== values.length && sampleNumber % Math.ceil(values.length / 18) !== 0) return "";
    return `<text class="trend-x-tick" x="${x(index)}" y="${height - margin.bottom + 18}" text-anchor="middle">${sampleNumber}</text>`;
  }).join("");

  return `
    <svg class="trend-chart" style="width:${baseWidth}px;height:${height}px" viewBox="0 0 ${width} ${height}" role="img" aria-label="I-MR control chart for ${escapeHtml(column.dataName || column.header)}">
      <title>I-MR control chart</title>
      <text class="trend-title" x="${margin.left}" y="24">Individuals and moving range control charts</text>
      ${panel(values, individualsLimits, margin.top + 24, `Individuals (${column.unit || column.header}) · Ī ${mean.toPrecision(4)} · MR̄ ${averageMovingRange.toPrecision(4)}`)}
      ${panel(movingRanges, rangeLimits, margin.top + 24 + panelHeight + gap, "Moving range (consecutive sample difference)", 1)}
      ${sampleTicks}
      <text class="trend-axis-label" x="${margin.left + plotWidth / 2}" y="${height - 10}" text-anchor="middle">Sample order</text>
    </svg>
  `;
}

function boxPlotSvg(values, column, axisIndex, zoomScale = 1) {
  const axis = column.xAxes[axisIndex];
  if (!axis) return '<div class="empty">Select an X column to group measurements.</div>';
  const grouped = new Map();
  values.forEach((value, index) => {
    const hierarchy = column.xHierarchyValues?.[index] || [];
    const category = String(hierarchy[axisIndex] ?? "(blank)");
    if (!grouped.has(category)) grouped.set(category, []);
    grouped.get(category).push(value);
  });
  const groups = [...grouped.entries()]
    .map(([name, items]) => ({name, items: items.sort((a, b) => a - b)}))
    .sort((a, b) => a.name.localeCompare(b.name, undefined, {numeric: true}));
  const baseWidth = Math.min(1000, Math.max(900, 180 + groups.length * 82));
  const height = 440;
  const margin = {left: 82, right: 40, top: 58, bottom: 86};
  const width = baseWidth + (baseWidth - margin.left - margin.right) * (zoomScale - 1);
  const plotWidth = width - margin.left - margin.right;
  const plotHeight = height - margin.top - margin.bottom;
  const allValues = groups.flatMap(group => group.items);
  const specValues = [column.lsl, column.usl]
    .filter(value => value != null && Number.isFinite(Number(value)))
    .map(Number);
  const minValue = Math.min(...allValues, ...specValues);
  const maxValue = Math.max(...allValues, ...specValues);
  const spread = maxValue - minValue || Math.max(Math.abs(minValue) * 0.1, 1);
  const min = minValue - spread * 0.12;
  const max = maxValue + spread * 0.12;
  const y = value => margin.top + (max - value) * plotHeight / (max - min);
  const x = index => margin.left + (index + 0.5) * plotWidth / groups.length;
  const quantile = (sorted, fraction) => {
    const position = (sorted.length - 1) * fraction;
    const lower = Math.floor(position);
    const upper = Math.ceil(position);
    return sorted[lower] + (sorted[upper] - sorted[lower]) * (position - lower);
  };
  const ticks = Array.from({length: 6}, (_, index) => min + (max - min) * index / 5);
  const boxes = groups.map((group, index) => {
    const q1 = quantile(group.items, 0.25);
    const median = quantile(group.items, 0.5);
    const q3 = quantile(group.items, 0.75);
    const iqr = q3 - q1;
    const lowerFence = q1 - 1.5 * iqr;
    const upperFence = q3 + 1.5 * iqr;
    const inliers = group.items.filter(value => value >= lowerFence && value <= upperFence);
    const whiskerMin = Math.min(...inliers);
    const whiskerMax = Math.max(...inliers);
    const centerX = x(index);
    const boxWidth = Math.min(48, plotWidth / groups.length * 0.58);
    const showCategoryLabel = groups.length <= Math.max(12, Math.floor(20 * zoomScale))
      || index % Math.ceil(groups.length / Math.max(12, Math.floor(20 * zoomScale))) === 0;
    return `
      <line class="box-whisker" x1="${centerX}" y1="${y(whiskerMax)}" x2="${centerX}" y2="${y(whiskerMin)}"/>
      <line class="box-whisker" x1="${centerX - boxWidth / 4}" y1="${y(whiskerMax)}" x2="${centerX + boxWidth / 4}" y2="${y(whiskerMax)}"/>
      <line class="box-whisker" x1="${centerX - boxWidth / 4}" y1="${y(whiskerMin)}" x2="${centerX + boxWidth / 4}" y2="${y(whiskerMin)}"/>
      <rect class="box-rect" x="${centerX - boxWidth / 2}" y="${y(q3)}" width="${boxWidth}" height="${Math.max(1, y(q1) - y(q3))}"><title>${escapeHtml(group.name)} · n=${group.items.length} · Q1=${q1.toPrecision(4)} · Median=${median.toPrecision(4)} · Q3=${q3.toPrecision(4)}</title></rect>
      <line class="box-median" x1="${centerX - boxWidth / 2}" y1="${y(median)}" x2="${centerX + boxWidth / 2}" y2="${y(median)}"/>
      ${group.items.filter(value => value < lowerFence || value > upperFence).map(value => `<circle class="box-outlier" cx="${centerX}" cy="${y(value)}" r="3.5"><title>${escapeHtml(group.name)} outlier: ${value}</title></circle>`).join("")}
      ${showCategoryLabel ? `<text class="trend-x-tick" x="${centerX}" y="${height - margin.bottom + 22}" text-anchor="middle">${escapeHtml(group.name.length > 18 ? `${group.name.slice(0, 17)}…` : group.name)}</text><text class="trend-tick" x="${centerX}" y="${height - margin.bottom + 42}" text-anchor="middle">n=${group.items.length}</text>` : ""}
    `;
  }).join("");
  const boxUsl = parseSpecLimit(column.usl);
  const boxLsl = parseSpecLimit(column.lsl);
  return `
    <svg class="trend-chart" style="width:${baseWidth}px;height:${height}px" viewBox="0 0 ${width} ${height}" role="img" aria-label="Box plot grouped by ${escapeHtml(axis.column)}">
      <defs><clipPath id="box-plot-data-clip"><rect x="${margin.left}" y="${margin.top}" width="${plotWidth}" height="${height - margin.top - margin.bottom + 50}"/></clipPath></defs>
      <title>Box plot by ${escapeHtml(axis.column)}</title>
      <text class="trend-title" x="${margin.left}" y="26">Measurement distribution by ${escapeHtml(axis.column)}</text>
      ${ticks.map(value => `
        <line class="trend-grid" x1="${margin.left}" y1="${y(value)}" x2="${width - margin.right}" y2="${y(value)}"/>
        <text class="trend-tick" x="${margin.left - 10}" y="${y(value) + 4}" text-anchor="end">${value.toPrecision(4)}</text>
      `).join("")}
      <g clip-path="url(#box-plot-data-clip)">
        ${boxUsl !== null ? `<line class="capability-spec-line" x1="${margin.left}" y1="${y(boxUsl)}" x2="${width - margin.right}" y2="${y(boxUsl)}"/><text class="capability-spec-label" x="${width - margin.right - 4}" y="${y(boxUsl) - 5}" text-anchor="end">USL ${boxUsl}</text>` : ""}
        ${boxLsl !== null ? `<line class="capability-spec-line" x1="${margin.left}" y1="${y(boxLsl)}" x2="${width - margin.right}" y2="${y(boxLsl)}"/><text class="capability-spec-label" x="${width - margin.right - 4}" y="${y(boxLsl) - 5}" text-anchor="end">LSL ${boxLsl}</text>` : ""}
        ${boxes}
      </g>
      <line class="trend-axis" x1="${margin.left}" y1="${height - margin.bottom}" x2="${width - margin.right}" y2="${height - margin.bottom}"/>
      <text class="trend-axis-label" x="${margin.left + plotWidth / 2}" y="${height - 8}" text-anchor="middle">${escapeHtml(axis.column)} · ${escapeHtml(column.header)}${column.unit ? ` (${escapeHtml(column.unit)})` : ""}</text>
      <text class="trend-axis-label" transform="translate(20,${margin.top + plotHeight / 2}) rotate(-90)" text-anchor="middle">${escapeHtml(column.header)}${column.unit ? ` (${escapeHtml(column.unit)})` : ""}</text>
    </svg>
  `;
}

function paretoSvg(values, column, axisIndex, zoomScale = 1) {
  const axis = column.xAxes[axisIndex];
  if (!axis) return '<div class="empty">Select an X column to group observations.</div>';
  const grouped = new Map();
  values.forEach((value, index) => {
    const hierarchy = column.xHierarchyValues?.[index] || [];
    const category = String(hierarchy[axisIndex] ?? "(blank)");
    grouped.set(category, (grouped.get(category) || 0) + 1);
  });
  const groups = [...grouped.entries()]
    .map(([name, count]) => ({name, count}))
    .sort((a, b) => b.count - a.count || a.name.localeCompare(b.name, undefined, {numeric: true}));
  if (!groups.length) return '<div class="empty">No observations are available for this grouping.</div>';
  const total = groups.reduce((sum, group) => sum + group.count, 0);
  const baseWidth = Math.min(1000, Math.max(900, 180 + groups.length * 82));
  const height = 440;
  const margin = {left: 76, right: 72, top: 58, bottom: 86};
  const width = baseWidth + (baseWidth - margin.left - margin.right) * (zoomScale - 1);
  const plotWidth = width - margin.left - margin.right;
  const plotHeight = height - margin.top - margin.bottom;
  const maxCount = Math.max(...groups.map(group => group.count));
  const x = index => margin.left + (index + 0.5) * plotWidth / groups.length;
  const barWidth = Math.min(52, plotWidth / groups.length * 0.65);
  const y = count => margin.top + plotHeight - count * plotHeight / maxCount;
  let cumulative = 0;
  const bars = groups.map((group, index) => {
    cumulative += group.count;
    const percent = cumulative / total * 100;
    const barTop = Math.max(margin.top, y(group.count));
    const maxCategoryLabels = Math.max(12, Math.floor(20 * zoomScale));
    const showCategoryLabel = groups.length <= maxCategoryLabels
      || index % Math.ceil(groups.length / maxCategoryLabels) === 0;
    return `
      <rect class="pareto-bar" x="${x(index) - barWidth / 2}" y="${barTop}" width="${barWidth}" height="${margin.top + plotHeight - barTop}"><title>${escapeHtml(group.name)}: ${group.count} observations (${(group.count / total * 100).toFixed(1)}%)</title></rect>
      <text class="pareto-count" x="${x(index)}" y="${Math.max(margin.top + 14, y(group.count) - 7)}" text-anchor="middle">${group.count}</text>
      <circle class="pareto-point" cx="${x(index)}" cy="${margin.top + plotHeight - percent * plotHeight / 100}" r="3.5"><title>Cumulative: ${percent.toFixed(1)}%</title></circle>
      ${showCategoryLabel ? `<text class="trend-x-tick" x="${x(index)}" y="${height - margin.bottom + 22}" text-anchor="middle">${escapeHtml(group.name.length > 18 ? `${group.name.slice(0, 17)}…` : group.name)}</text>` : ""}
    `;
  });
  cumulative = 0;
  const linePoints = groups.map((group, index) => {
    cumulative += group.count;
    return `${x(index)},${margin.top + plotHeight - cumulative / total * plotHeight}`;
  }).join(" ");
  const tickCount = Math.min(6, maxCount + 1);
  const ticks = Array.from({length: tickCount}, (_, index) =>
    Math.round(maxCount * index / Math.max(tickCount - 1, 1))
  ).filter((value, index, all) => all.indexOf(value) === index);
  return `
    <svg class="trend-chart" style="width:${baseWidth}px;height:${height}px" viewBox="0 0 ${width} ${height}" role="img" aria-label="Pareto chart of observations by ${escapeHtml(axis.column)}">
    <title>Pareto by ${escapeHtml(axis.column)}</title>
      <text class="trend-title" x="${margin.left}" y="26">Observations by ${escapeHtml(axis.column)} · ${total} total</text>
      <rect class="capability-legend-swatch" x="${margin.left}" y="38" width="14" height="12"/>
      <text class="trend-legend-label" x="${margin.left + 21}" y="49">Frequency</text>
      <line class="pareto-line" x1="${margin.left + 132}" y1="44" x2="${margin.left + 156}" y2="44"/>
      <text class="trend-legend-label" x="${margin.left + 163}" y="49">Cumulative %</text>
      ${ticks.map(value => `
        <line class="trend-grid" x1="${margin.left}" y1="${y(value)}" x2="${width - margin.right}" y2="${y(value)}"/>
        <text class="trend-tick" x="${margin.left - 9}" y="${y(value) + 4}" text-anchor="end">${value}</text>
      `).join("")}
      ${bars.join("")}
      <polyline class="pareto-line" points="${linePoints}"/>
      <text class="trend-tick" x="${width - margin.right + 8}" y="${margin.top + 4}">100%</text>
      <text class="trend-tick" x="${width - margin.right + 8}" y="${margin.top + plotHeight}">0%</text>
      <line class="trend-axis" x1="${margin.left}" y1="${margin.top + plotHeight}" x2="${width - margin.right}" y2="${margin.top + plotHeight}"/>
      <text class="trend-axis-label" x="${margin.left + plotWidth / 2}" y="${height - 8}" text-anchor="middle">${escapeHtml(axis.column)}</text>
      <text class="trend-axis-label" transform="translate(19,${margin.top + plotHeight / 2}) rotate(-90)" text-anchor="middle">Frequency</text>
    </svg>
  `;
}

function calculateCapability(values, column) {
  const lsl = parseSpecLimit(column?.lsl);
  const usl = parseSpecLimit(column?.usl);
  if (
    values.length < 2
    || (lsl === null && usl === null)
    || (lsl !== null && usl !== null && usl <= lsl)
  ) {
    return null;
  }
  const mean = values.reduce((sum, value) => sum + value, 0) / values.length;
  const variance = values.reduce((sum, value) => sum + (value - mean) ** 2, 0)
    / (values.length - 1);
  const sigma = Math.sqrt(variance);
  if (!Number.isFinite(sigma) || sigma === 0) return null;
  const cpu = usl !== null ? (usl - mean) / (3 * sigma) : null;
  const cpl = lsl !== null ? (mean - lsl) / (3 * sigma) : null;
  const cp = lsl !== null && usl !== null ? (usl - lsl) / (6 * sigma) : null;
  const cpk = cpl !== null && cpu !== null ? Math.min(cpu, cpl) : (cpl ?? cpu);
  return {
    mean,
    sigma,
    cpu,
    cpl,
    cp,
    cpk,
    lsl,
    usl,
  };
}

function capabilitySvg(values, column, capability, zoomScale = 1) {
  const baseWidth = 1000;
  const height = 420;
  const margin = {top: 56, right: 110, bottom: 70, left: 76};
  const width = baseWidth + (baseWidth - margin.left - margin.right) * (zoomScale - 1);
  const plotWidth = width - margin.left - margin.right;
  const plotHeight = height - margin.top - margin.bottom;
  const minimum = Math.min(...values);
  const maximum = Math.max(...values);
  const spread = Math.max(maximum - minimum, capability.sigma * 2, 1e-9);
  const baseMin = Math.min(minimum, capability.mean - 3.5 * capability.sigma)
    - spread * 0.08;
  const baseMax = Math.max(maximum, capability.mean + 3.5 * capability.sigma)
    + spread * 0.08;
  const viewMin = baseMin;
  const viewMax = baseMax;
  const showLsl = capability.lsl !== null && capability.lsl >= viewMin && capability.lsl <= viewMax;
  const showUsl = capability.usl !== null && capability.usl >= viewMin && capability.usl <= viewMax;
  const x = value => margin.left + (value - viewMin) * plotWidth / (viewMax - viewMin);
  const binCount = Math.max(5, Math.min(20, Math.ceil(Math.sqrt(values.length))));
  const binWidth = (viewMax - viewMin) / binCount;
  const bins = Array.from({length: binCount}, () => 0);
  values.filter(value => value >= viewMin && value <= viewMax).forEach(value => {
    const bin = Math.min(binCount - 1, Math.max(0, Math.floor((value - viewMin) / binWidth)));
    bins[bin] += 1;
  });
  const curve = Array.from({length: 81}, (_, index) => {
    const value = viewMin + (viewMax - viewMin) * index / 80;
    const z = (value - capability.mean) / capability.sigma;
    const density = Math.exp(-0.5 * z * z) / (capability.sigma * Math.sqrt(2 * Math.PI));
    return {value, count: density * values.length * binWidth};
  });
  const maxCount = Math.max(...bins, ...curve.map(point => point.count), 1);
  const y = count => margin.top + plotHeight - count * plotHeight / (maxCount * 1.12);
  const bars = bins.map((count, index) => {
    const left = viewMin + index * binWidth;
    const barX = x(left) + 1;
    const barWidth = Math.max(0, x(left + binWidth) - x(left) - 2);
    return `<rect class="capability-bar" x="${barX}" y="${y(count)}" width="${barWidth}" height="${margin.top + plotHeight - y(count)}"><title>${count} sample(s)</title></rect>`;
  }).join("");
  const curvePath = curve.map((point, index) =>
    `${index ? "L" : "M"} ${x(point.value).toFixed(2)} ${y(point.count).toFixed(2)}`
  ).join(" ");
  const tickStep = (viewMax - viewMin) / 6;
  const xTicks = Array.from({length: 7}, (_, index) => {
    const value = viewMin + tickStep * index;
    return `
      <line class="trend-grid" x1="${x(value)}" y1="${margin.top}" x2="${x(value)}" y2="${margin.top + plotHeight}"/>
      <text class="trend-tick" x="${x(value)}" y="${margin.top + plotHeight + 22}" text-anchor="middle">${value.toPrecision(4)}</text>
    `;
  }).join("");
  const specs = [
    ...(capability.lsl !== null ? [{label: "LSL", value: capability.lsl, visible: showLsl}] : []),
    ...(capability.usl !== null ? [{label: "USL", value: capability.usl, visible: showUsl}] : []),
  ].map(spec => spec.visible
    ? `<line class="capability-spec-line" x1="${x(spec.value)}" y1="${margin.top}" x2="${x(spec.value)}" y2="${margin.top + plotHeight}"/><text class="capability-spec-label" x="${x(spec.value) + 6}" y="${margin.top + 16}">${spec.label} ${spec.value}</text>`
    : `<text class="capability-spec-offscale" x="${spec.label === "LSL" ? margin.left : margin.left + plotWidth}" y="${margin.top + (spec.label === "LSL" ? 34 : 50)}" text-anchor="${spec.label === "LSL" ? "start" : "end"}">${spec.label} ${spec.value} (outside view)</text>`
  ).join("");
  const meanX = x(capability.mean);

  return `
    <svg class="trend-chart capability-svg" style="width:${baseWidth}px;height:${height}px" viewBox="0 0 ${width} ${height}" role="img" aria-label="Cpk process capability histogram for ${escapeHtml(column.dataName || column.header)}">
      <title>Process capability distribution for ${escapeHtml(column.dataName || column.header)}</title>
      <text class="trend-title" x="${margin.left}" y="24">Measurement distribution and fitted normal curve</text>
      <rect class="capability-legend-swatch" x="${margin.left}" y="39" width="14" height="12"/>
      <text class="trend-legend-label" x="${margin.left + 21}" y="50">Observed samples</text>
      <line class="capability-curve" x1="${margin.left + 150}" y1="45" x2="${margin.left + 174}" y2="45"/>
      <text class="trend-legend-label" x="${margin.left + 181}" y="50">Fitted normal distribution</text>
      ${xTicks}
      ${bars}
      <path class="capability-curve" d="${curvePath}"/>
      <line class="capability-mean-line" x1="${meanX}" y1="${margin.top}" x2="${meanX}" y2="${margin.top + plotHeight}"/>
      <text class="capability-mean-label" x="${meanX + 6}" y="${margin.top + plotHeight - 8}">Mean ${capability.mean.toPrecision(5)}</text>
      ${specs}
      <line class="trend-axis" x1="${margin.left}" y1="${margin.top + plotHeight}" x2="${margin.left + plotWidth}" y2="${margin.top + plotHeight}"/>
      <line class="trend-axis" x1="${margin.left}" y1="${margin.top}" x2="${margin.left}" y2="${margin.top + plotHeight}"/>
      <text class="trend-axis-label" x="${margin.left + plotWidth / 2}" y="${height - 12}" text-anchor="middle">${escapeHtml(column.header)}${column.unit ? ` (${escapeHtml(column.unit)})` : ""}</text>
      <text class="trend-axis-label" transform="translate(20,${margin.top + plotHeight / 2}) rotate(-90)" text-anchor="middle">Sample count</text>
    </svg>
  `;
}

function renderCapabilityAnalysis(values, column, zoomScale = 1) {
  const capability = calculateCapability(values, column);
  if (!capability) {
    return '<div class="empty">Capability analysis requires at least two varying measurements and at least one valid specification limit (LSL or USL).</div>';
  }
  const metrics = [
    ["Cp", capability.cp],
    ["Cpk", capability.cpk],
    ["Cpu", capability.cpu],
    ["Cpl", capability.cpl],
    ["Sample σ", capability.sigma],
  ];
  return `
    <section class="capability-analysis">
      <h4>Process capability</h4>
      <div class="capability-metrics">
        ${metrics.map(([label, value]) => `
          <div class="${label === "Cpk" ? "capability-primary" : ""}">
            <span>${label}</span><strong>${value === null || value === undefined ? "-" : value.toFixed(3)}</strong>
          </div>
        `).join("")}
      </div>
      ${analysisChartViewport(capabilitySvg(values, column, capability, zoomScale))}
      <p class="muted capability-note">Capability indices assume a stable, approximately normal process. Confirm process stability before interpreting Cp/Cpk.</p>
    </section>
  `;
}

function trendSvg(values, xAxes, column, zoomScale = 1) {
  if (!values?.length) return '<div class="empty">No numeric measurements to plot.</div>';

  const baseWidth = 1000;
  const plotHeight = 330;
  const margin = {
    top: 78,
    right: 120,
    bottom: 56 + Math.max(xAxes.length, 1) * 38,
    left: 94,
  };
  const width = baseWidth + (baseWidth - margin.left - margin.right) * (zoomScale - 1);
  const height = margin.top + plotHeight + margin.bottom;
  const plotWidth = width - margin.left - margin.right;
  const mean = values.reduce((sum, value) => sum + value, 0) / values.length;
  const referenceLines = [
    {label: "USL", value: parseSpecLimit(column.usl), color: "var(--npi-danger)", dash: "7 5"},
    {label: "Target", value: parseSpecLimit(column.target), color: "var(--npi-muted)", dash: "3 4"},
    {label: "Mean", value: mean, color: "var(--npi-chart-teal)", dash: "2 5"},
    {label: "LSL", value: parseSpecLimit(column.lsl), color: "var(--npi-danger)", dash: "7 5"},
  ].filter(line => line.value !== null && Number.isFinite(line.value));
  const domainValues = [...values, ...referenceLines.map(line => line.value)];
  let min = domainValues.reduce((current, value) => Math.min(current, value), Infinity);
  let max = domainValues.reduce((current, value) => Math.max(current, value), -Infinity);
  const range = max - min || Math.max(Math.abs(max) * 0.1, 1);
  min -= range * 0.1;
  max += range * 0.1;
  const scaleY = value => margin.top + (max - value) * plotHeight / (max - min);
  const scaleX = index => margin.left
    + index * plotWidth / Math.max(values.length - 1, 1);
  const rawStep = (max - min) / 6;
  const magnitude = 10 ** Math.floor(Math.log10(rawStep));
  const normalizedStep = rawStep / magnitude;
  const step = (normalizedStep <= 1 ? 1 : normalizedStep <= 2 ? 2 : normalizedStep <= 5 ? 5 : 10) * magnitude;
  const tickDigits = Math.max(0, Math.min(8, -Math.floor(Math.log10(step))));
  const firstTick = Math.ceil(min / step) * step;
  const yTicks = [];
  for (let value = firstTick; value <= max && yTicks.length < 20; value += step) {
    yTicks.push(value);
  }
  const xAxesLabel = (xAxes || []).map(axis => axis.column).join(" › ") || "Observation";
  const title = `${column.dataName || column.header}${column.unit ? ` (${column.unit})` : ""} by ${xAxesLabel}`;
  const pointString = values.map((value, index) =>
    `${scaleX(index).toFixed(2)},${scaleY(value).toFixed(2)}`
  ).join(" ");
  const grid = yTicks.map(value => `
    <line class="trend-grid" x1="${margin.left}" y1="${scaleY(value)}" x2="${width - margin.right}" y2="${scaleY(value)}"/>
    <text class="trend-tick" x="${margin.left - 12}" y="${scaleY(value) + 4}" text-anchor="end">${value.toFixed(tickDigits)}</text>
  `).join("");
  const limitLines = referenceLines.map(line => {
    const y = scaleY(line.value);
    return `
      <line x1="${margin.left}" y1="${y}" x2="${width - margin.right}" y2="${y}" stroke="${line.color}" stroke-width="1.7" stroke-dasharray="${line.dash}"/>
      <text class="trend-reference-label" x="${width - margin.right + 9}" y="${y + 4}" fill="${line.color}">${line.label} ${line.value.toPrecision(5)}</text>
    `;
  }).join("");
  const points = values.map((value, index) => {
    const hierarchy = column.xHierarchyValues?.[index] || [];
    const xLabel = xAxes.length
      ? xAxes.map((axis, axisIndex) => `${axis.column}: ${hierarchy[axisIndex] ?? "-"}`).join(" › ")
      : `Observation ${index + 1}`;
    const pointX = scaleX(index);
    const pointY = scaleY(value);
    const valueLabel = values.length <= 24
      ? `<text class="trend-value-label" x="${pointX}" y="${pointY - 9}" text-anchor="middle">${escapeHtml(value)}</text>`
      : "";
    return `${valueLabel}<circle class="trend-point" cx="${pointX}" cy="${pointY}" r="4.2"><title>${escapeHtml(`${xLabel} — ${value}${column.unit ? ` ${column.unit}` : ""}`)}</title></circle>`;
  }).join("");
  const maxXAxisLabels = Math.max(12, Math.floor(20 * zoomScale));
  const hierarchyRows = xAxes.length
    ? xAxes.map((axis, axisIndex) => ({axis, axisIndex})).reverse().map(({axis, axisIndex}, displayIndex) => {
        const rowY = height - margin.bottom + 26 + displayIndex * 38;
        const groups = [];
        for (let index = 0; index < values.length; index += 1) {
          const hierarchy = column.xHierarchyValues?.[index] || [];
          const value = String(hierarchy[axisIndex] ?? "-");
          const parentKey = JSON.stringify(
            hierarchy.slice(0, axisIndex).map(item => String(item ?? "-"))
          );
          const previous = groups[groups.length - 1];
          if (previous && previous.value === value && previous.parentKey === parentKey) {
            previous.end = index;
          } else {
            groups.push({start: index, end: index, value, parentKey});
          }
        }
        const labelStep = Math.ceil(groups.length / maxXAxisLabels);
        const groupMarkup = groups.map((group, groupIndex) => {
          if (groups.length > maxXAxisLabels && groupIndex % labelStep !== 0 && groupIndex !== groups.length - 1) return "";
          const left = group.start === 0
            ? margin.left
            : (scaleX(group.start - 1) + scaleX(group.start)) / 2;
          const right = group.end === values.length - 1
            ? width - margin.right
            : (scaleX(group.end) + scaleX(group.end + 1)) / 2;
          const maxCharacters = Math.max(3, Math.floor((right - left - 8) / 7));
          const label = group.value.length > maxCharacters
            ? `${group.value.slice(0, maxCharacters - 1)}…`
            : group.value;
          return `
            <line class="trend-hierarchy-boundary" x1="${left}" y1="${rowY - 15}" x2="${right}" y2="${rowY - 15}"/>
            <line class="trend-hierarchy-boundary" x1="${left}" y1="${rowY - 15}" x2="${left}" y2="${rowY - 8}"/>
            <line class="trend-hierarchy-boundary" x1="${right}" y1="${rowY - 15}" x2="${right}" y2="${rowY - 8}"/>
            <text class="trend-x-tick" x="${(left + right) / 2}" y="${rowY}" text-anchor="middle">
              <title>${escapeHtml(group.value)}</title>${escapeHtml(label)}
            </text>
          `;
        }).join("");
        return `<text class="trend-axis-label trend-hierarchy-name" x="${margin.left - 12}" y="${rowY}" text-anchor="end">${escapeHtml(axis.column)}</text>${groupMarkup}`;
      }).join("")
    : values.map((_, index) => {
        const labelStep = Math.ceil(values.length / maxXAxisLabels);
        if (values.length > maxXAxisLabels && index % labelStep !== 0 && index !== values.length - 1) return "";
        return `<text class="trend-x-tick" x="${scaleX(index)}" y="${height - margin.bottom + 26}" text-anchor="middle">${index + 1}</text>`;
      }).join("");
  const legend = [
    {label: "Measurement", color: "var(--npi-chart-blue)", kind: "series"},
    ...referenceLines.map(line => ({label: line.label, color: line.color, kind: "line"})),
  ];
  let legendX = margin.left;
  const legendMarkup = legend.map(item => {
    const x = legendX;
    legendX += item.label.length * 8 + 48;
    return item.kind === "series"
      ? `<circle cx="${x + 6}" cy="50" r="4" fill="${item.color}"/><text class="trend-legend-label" x="${x + 17}" y="54">${item.label}</text>`
      : `<line x1="${x}" y1="50" x2="${x + 18}" y2="50" stroke="${item.color}" stroke-width="2" stroke-dasharray="5 3"/><text class="trend-legend-label" x="${x + 24}" y="54">${item.label}</text>`;
  }).join("");

  return `
    <svg class="trend-chart" style="width:${baseWidth}px;height:${height}px" viewBox="0 0 ${width} ${height}" role="img" aria-label="${escapeHtml(title)}">
      <defs><clipPath id="trend-data-clip"><rect x="${margin.left}" y="${margin.top}" width="${plotWidth + margin.right}" height="${plotHeight}"/></clipPath></defs>
      <title>${escapeHtml(title)}</title>
      <text class="trend-title" x="${margin.left}" y="24">${escapeHtml(title)}</text>
      ${legendMarkup}
      ${grid}
      <line class="trend-axis" x1="${margin.left}" y1="${margin.top}" x2="${margin.left}" y2="${height - margin.bottom}"/>
      <line class="trend-axis" x1="${margin.left}" y1="${height - margin.bottom}" x2="${width - margin.right}" y2="${height - margin.bottom}"/>
      <g clip-path="url(#trend-data-clip)">
        ${limitLines}
        <polyline class="trend-series" points="${pointString}"/>
        ${points}
      </g>
      ${hierarchyRows}
      <text class="trend-axis-label" transform="translate(21,${margin.top + plotHeight / 2}) rotate(-90)" text-anchor="middle">${escapeHtml(column.header)}${column.unit ? ` (${escapeHtml(column.unit)})` : ""}</text>
    </svg>
  `;
}
