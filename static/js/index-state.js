const E = value => String(value ?? "")
  .replaceAll("&", "&amp;")
  .replaceAll("<", "&lt;")
  .replaceAll(">", "&gt;")
  .replaceAll('"', "&quot;")
  .replaceAll("'", "&#39;");
const J = value => E(JSON.stringify(value ?? ""));

let currentUser = null;
let role = null;
let productData = null;
let currentRequest = null;
let currentSubmission = null;
let selection = null;
let previewReturnHtml = null;
let activeOperators = [];
let currentCombinedGroupId = null;
let currentCombinedSubmissionIds = {};
let currentCombinedRequestIds = [];
let currentAnalysisData = null;
let currentQcTool = "histogram";
let currentAnalysisGroupAxis = "0";
let currentAnalysisZoomScale = 1;

let ownerLastQuery = "AHPM4_SIC";

let navigationState = {
  source: null,
  listStatus: "",
  requestId: null,
  productCode: "",
};

let requestHistoryFilters = {};
let requestHistorySelectedId = null;
let dashboardRequestSelection = null;
