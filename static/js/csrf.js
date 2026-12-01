const CSRF_COOKIE_NAME = "npi_csrf_token";
const CSRF_HEADER_NAME = "X-CSRF-Token";
const CSRF_TOKEN_ENDPOINT = "/api/auth/csrf-token";
const CSRF_MUTATING_METHODS = new Set(["POST", "PUT", "PATCH", "DELETE"]);
let cachedCsrfToken = "";

function isCsrfProtectedMethod(method) {
  return CSRF_MUTATING_METHODS.has(String(method || "GET").trim().toUpperCase());
}

function readCsrfCookie() {
  if (typeof document === "undefined" || typeof document.cookie !== "string") {
    return "";
  }
  const entries = document.cookie.split(";");
  for (const entry of entries) {
    const trimmed = entry.trim();
    if (!trimmed) continue;
    const separator = trimmed.indexOf("=");
    if (separator <= 0) continue;
    const name = trimmed.slice(0, separator).trim();
    if (name !== CSRF_COOKIE_NAME) continue;
    const rawValue = trimmed.slice(separator + 1).trim();
    try {
      return decodeURIComponent(rawValue);
    } catch {
      return rawValue;
    }
  }
  return "";
}

function setCsrfToken(token) {
  const value = String(token || "").trim();
  if (value) {
    cachedCsrfToken = value;
  }
  return cachedCsrfToken;
}

function getCsrfToken() {
  return readCsrfCookie() || cachedCsrfToken || "";
}

async function refreshCsrfToken() {
  try {
    const response = await fetch(CSRF_TOKEN_ENDPOINT, {
      credentials: "same-origin",
      cache: "no-store",
    });
    if (!response.ok) {
      return getCsrfToken();
    }
    let data = {};
    try {
      data = await response.json();
    } catch {
      data = {};
    }
    if (data && typeof data.csrfToken === "string" && data.csrfToken.trim()) {
      return setCsrfToken(data.csrfToken);
    }
    return getCsrfToken();
  } catch {
    return getCsrfToken();
  }
}

function withCsrfHeaders(options = {}, token = getCsrfToken(), force = false) {
  if (!isCsrfProtectedMethod(options.method) || !token) {
    return options;
  }
  if (typeof Headers !== "undefined" && options.headers instanceof Headers) {
    const headers = new Headers(options.headers);
    if (force || !headers.has(CSRF_HEADER_NAME)) {
      headers.set(CSRF_HEADER_NAME, token);
    }
    return {...options, headers};
  }
  if (Array.isArray(options.headers)) {
    const entries = options.headers.filter(
      ([key]) => !(force && String(key).toLowerCase() === "x-csrf-token")
    );
    const hasHeader = entries.some(
      ([key]) => String(key).toLowerCase() === "x-csrf-token"
    );
    if (!hasHeader) {
      entries.push([CSRF_HEADER_NAME, token]);
    }
    return {...options, headers: entries};
  }
  const existing = {...(options.headers || {})};
  const existingKey = Object.keys(existing).find(
    key => key.toLowerCase() === "x-csrf-token"
  );
  if (existingKey) {
    if (!force) return options;
    delete existing[existingKey];
  }
  existing[CSRF_HEADER_NAME] = token;
  return {...options, headers: existing};
}

async function isCsrfErrorResponse(response) {
  if (!response || response.status !== 403 || typeof response.clone !== "function") {
    return false;
  }
  try {
    const payload = await response.clone().json();
    return payload?.status === "CSRF_ERROR";
  } catch {
    return false;
  }
}

async function csrfFetch(url, options = {}) {
  const baseOptions = {credentials: "same-origin", ...options};
  if (!isCsrfProtectedMethod(baseOptions.method)) {
    return fetch(url, baseOptions);
  }
  let token = getCsrfToken();
  if (!token) {
    token = await refreshCsrfToken();
  }
  const response = await fetch(url, withCsrfHeaders(baseOptions, token, false));
  if (!(await isCsrfErrorResponse(response))) {
    return response;
  }
  const refreshedToken = await refreshCsrfToken();
  if (!refreshedToken) {
    return response;
  }
  return fetch(url, withCsrfHeaders(baseOptions, refreshedToken, true));
}
