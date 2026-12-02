const AdminUpdates = (() => {
  const base = "/api/admin/updates";
  const storageKey = "admin-update-intent";
  const autoKey = "admin-update-auto";
  const terminal = new Set(["succeeded", "rolled_back", "failed", "blocked"]);
  const delays = [1000, 2000, 4000, 8000, 10000, 10000, 10000, 10000];
  const el = id => document.getElementById(id);
  let token = "", available = false, supervisorAvailable = false, busy = false, packages = [], intent = null;
  let job = null, timer = null, attempts = 0, generation = 0, initialized = false;
  let supervisorVersion = "", plan = null, dialogOpener = "updatesApply";

  function readAuto() {
    try {
      const saved = JSON.parse(sessionStorage.getItem(autoKey) || "null");
      return saved && Array.isArray(saved.done) ? saved : null;
    } catch { return null; }
  }
  function saveAuto(value) {
    try {
      if (value) sessionStorage.setItem(autoKey, JSON.stringify(value));
      else sessionStorage.removeItem(autoKey);
      return true;
    } catch { return false; }
  }
  function newer(left, right) {
    const a = left.split(".").map(Number), b = right.split(".").map(Number);
    for (let index = 0; index < 3; index++) if (a[index] !== b[index]) return a[index] > b[index];
    return false;
  }
  function stepId(item) { return `${item.type}:${item.version}`; }
  function nextStep(pair, done) {
    // Supervisor first: a published supervisor declares the currently active pair as compatible.
    const supervisor = supervisorAvailable && supervisorVersion ? packages
      .filter(item => item.type === "supervisor" && item.compatible && newer(item.version, supervisorVersion)
        && !done.includes(stepId(item)))
      .sort((left, right) => newer(left.version, right.version) ? -1 : 1)[0] : null;
    if (supervisor) return supervisor;
    return pair && !done.includes(stepId(pair)) ? pair : null;
  }
  function describe(item) {
    return item.type === "pair"
      ? `release ${item.version} (UI ${item.ui.version}, Backend ${item.backend.version})`
      : `${kindLabel(item.type)} ${item.version}`;
  }

  function readIntent() {
    try {
      const saved = JSON.parse(sessionStorage.getItem(storageKey) || "null");
      return saved && typeof saved.idempotencyKey === "string" ? saved : null;
    } catch { return null; }
  }

  function saveIntent(value) {
    try {
      if (value) sessionStorage.setItem(storageKey, JSON.stringify(value));
      else sessionStorage.removeItem(storageKey);
      intent = value;
      return true;
    } catch { return false; }
  }

  function message(text) { el("updatesMessage").textContent = text; }
  function tuple(value) {
    return value ? `UI: ${value.ui ?? "Unknown"} · Backend: ${value.backend ?? "Unknown"}` : "Unknown";
  }
  function kindLabel(kind) { return kind === "pair" ? "Release" : kind === "ui" ? "UI" : kind === "supervisor" ? "Supervisor" : "Backend"; }
  function renderJob(value) {
    job = value || null;
    const actor = job && job.actor && typeof job.actor === "object"
      ? job.actor.name || job.actor.id || "Unknown" : job && job.actor || "Unknown";
    el("updatesJob").textContent = job
      ? `${kindLabel(job.type)} ${job.version} — ${job.state}\n${job.message || ""}\nActor: ${actor} · Updated: ${job.updatedAtUtc || "Unknown"}`
      : "None";
  }
  function selected() {
    const index = el("updatesPackage").value;
    return index === "" ? null : packages[Number(index)] || null;
  }
  function renderControls() {
    const running = Boolean(job && !terminal.has(job.state));
    const blocked = !available || !token || busy || running || Boolean(intent);
    el("updatesCheck").disabled = blocked;
    el("updatesAll").disabled = blocked;
    el("updatesPackage").disabled = blocked || packages.length === 0;
    el("updatesApply").disabled = blocked || !selected() || selected().compatible !== true;
    el("updatesResolve").hidden = !intent || Boolean(intent.jobId);
    el("updatesResolve").disabled = !available || !token || busy || running ||
      !intent || !intent.type || !intent.version || !intent.checksum;
  }
  function showError(error) {
    if (error.kind === "auth") {
      token = "";
      available = false;
      el("updatesSignIn").hidden = false;
      message("Your session has expired. Please sign in to continue.");
    } else {
      message(error.message || "Unable to contact the update service.");
    }
    renderControls();
  }

  async function request(path, options = {}) {
    let response;
    try {
      response = await fetch(base + path, {credentials: "same-origin", cache: "no-store", ...options});
    } catch {
      const error = new Error("Unable to reach the application.");
      error.kind = "network";
      throw error;
    }
    if (response.status === 401) {
      const error = new Error("Sign in required.");
      error.kind = "auth";
      throw error;
    }
    const contentType = response.headers.get("content-type") || "";
    if (!/^application\/json(?:\s*;|$)/i.test(contentType)) {
      const error = new Error("Invalid update service response.");
      error.kind = response.status >= 500 ? "unavailable" : "response";
      throw error;
    }
    let data;
    try { data = await response.json(); } catch {
      const error = new Error("Invalid update service response.");
      error.kind = response.status >= 500 ? "unavailable" : "response";
      throw error;
    }
    if (!data || typeof data !== "object" || Array.isArray(data)) {
      const error = new Error("Invalid update service response.");
      error.kind = "response";
      throw error;
    }
    if (!response.ok) {
      const error = new Error(typeof data.message === "string" ? data.message : `Request failed (${response.status}).`);
      error.kind = response.status >= 500 ? "unavailable" : "http";
      error.status = response.status;
      throw error;
    }
    if (response.status !== (path === "/apply" ? 202 : 200)) throw invalidResponse();
    return data;
  }

  function postOptions(data) {
    return {method: "POST", headers: {"Content-Type": "application/json", "X-CSRF-Token": token}, body: JSON.stringify(data)};
  }
  function invalidResponse() {
    const error = new Error("Invalid update service response.");
    error.kind = "response";
    return error;
  }
  function clearPackages() {
    packages = [];
    const option = document.createElement("option");
    option.value = "";
    option.textContent = "Select a package";
    el("updatesPackage").replaceChildren(option);
    el("updatesPackage").value = "";
    el("updatesDetails").textContent = "Select a package to view its notes and compatibility.";
  }
  function describeSelection() {
    const item = selected();
    el("updatesDetails").textContent = item && item.type === "pair"
      ? `Latest compatible release ${item.version}\nUI: ${item.ui.version} · Backend: ${item.backend.version}`
      : item
      ? `Compatibility: ${item.compatible ? "Compatible" : "Not compatible"}${item.reason ? ` — ${item.reason}` : ""}\nNotes: ${item.notes || "No release notes."}`
      : "Select a package to view its notes and compatibility.";
    renderControls();
  }
  async function loadCatalog() {
    clearPackages();
    const data = await request("/check", postOptions(supervisorAvailable ? {includeSupervisor: true} : {}));
    if (!Array.isArray(data.packages) || data.packages.some(item =>
      !item || !["ui", "backend", "supervisor"].includes(item.type) || typeof item.version !== "string" ||
      typeof item.checksum !== "string" || typeof item.compatible !== "boolean")) throw invalidResponse();
    const pair = data.recommendation;
    const versionPattern = /^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$/;
    const validVersion = value => typeof value === "string" && value.length <= 64 && versionPattern.test(value);
    const validChecksum = value => typeof value === "string" && /^[0-9a-f]{64}$/.test(value);
    if (pair != null && (!pair || pair.format !== 1 || !validVersion(pair.version) ||
        !validChecksum(pair.checksum) || !pair.ui || !pair.backend ||
        !validVersion(pair.ui.version) || !validVersion(pair.backend.version) ||
        !validChecksum(pair.ui.checksum) || !validChecksum(pair.backend.checksum))) throw invalidResponse();
    if (data.invalidPairCount !== undefined && (!Number.isInteger(data.invalidPairCount) || data.invalidPairCount < 0)) throw invalidResponse();
    packages = pair ? [{...pair, type: "pair", compatible: true}, ...data.packages] : data.packages;
    packages.forEach((item, index) => {
      const option = document.createElement("option");
      option.value = String(index);
      option.textContent = `${kindLabel(item.type)} — ${item.version}${item.compatible ? "" : " (incompatible)"}`;
      el("updatesPackage").appendChild(option);
    });
    if (pair) {
      el("updatesPackage").value = "0";
      describeSelection();
    }
    return {pair: pair ? packages[0] : null, data};
  }
  async function check() {
    if (el("updatesCheck").disabled) return;
    busy = true;
    plan = null;
    renderControls();
    message("Checking packages…");
    try {
      const {pair, data} = await loadCatalog();
      if (pair) {
        message(data.invalidPairCount ? "A newer release is invalid or incompatible. Latest compatible release ready to review." :
          "Latest compatible release ready to review.");
      } else {
        message(data.invalidPairCount ? "A release is invalid or incompatible. Review available packages." :
          packages.length ? "Select a package to review." :
          "recommendation" in data ? "No newer compatible release found." : "No packages found.");
      }
    } catch (error) { showError(error); }
    finally { busy = false; renderControls(); }
  }
  async function updateAll() {
    if (el("updatesAll").disabled) return;
    busy = true;
    plan = null;
    renderControls();
    message("Checking for updates…");
    try {
      const {pair} = await loadCatalog();
      const first = nextStep(pair, []);
      if (!first) {
        message("Everything is up to date.");
        return;
      }
      plan = first.type === "supervisor" && pair ? [first, pair] : [first];
      el("updatesConfirmText").textContent = `Install ${plan.map(describe).join(", then ")}?`;
      dialogOpener = "updatesAll";
      el("updatesDialog").showModal();
      el("updatesCancel").focus();
      message("Review the update plan.");
    } catch (error) { showError(error); }
    finally { busy = false; renderControls(); }
  }
  async function continueAuto(finished) {
    const auto = readAuto();
    if (!auto) return;
    if (!finished || finished.state !== "succeeded") {
      saveAuto(null);
      message(`Update stopped: ${kindLabel(finished && finished.type)} ${finished && finished.version || ""} ended as ${finished && finished.state || "unknown"}. Remaining steps were not started.`);
      return;
    }
    busy = true;
    renderControls();
    message("Checking for the next update…");
    try {
      const {pair} = await loadCatalog();
      const item = nextStep(pair, auto.done);
      busy = false;
      if (!item) {
        saveAuto(null);
        message("All updates installed.");
        return;
      }
      await start(item, auto);
    } catch (error) {
      saveAuto(null);
      showError(error);
    } finally { busy = false; renderControls(); }
  }

  function stopPolling() {
    if (timer !== null) clearTimeout(timer);
    timer = null;
    generation++;
  }
  function schedulePoll(healthy = false) {
    if (timer !== null) return;
    if (!healthy && attempts >= delays.length) {
      message("Reconnect attempts exhausted. Open Updates again to check the outcome; do not resubmit.");
      return;
    }
    const current = generation;
    timer = setTimeout(() => {
      timer = null;
      if (current === generation) return poll(current);
    }, healthy ? 4000 : delays[attempts++]);
  }
  async function poll(current) {
    try {
      if (intent && intent.jobId) {
        const data = await request(`/jobs/${encodeURIComponent(intent.jobId)}`);
        if (!data.job || typeof data.job.state !== "string" || data.job.id !== intent.jobId) throw invalidResponse();
        if (current !== generation) return;
        renderJob(data.job);
        if (terminal.has(data.job.state)) {
          saveIntent(null);
          message("Update finished. Refreshing actual versions…");
          await refreshStatus(false);
          await continueAuto(data.job);
          return;
        }
        message("Update in progress. The application may temporarily restart.");
      } else {
        await refreshStatus(false);
        if (current !== generation || !intent) return;
      }
      renderControls();
      attempts = 0;
      schedulePoll(true);
    } catch (error) {
      if (current !== generation) return;
      if (error.kind === "network" || error.kind === "unavailable") {
        message("Application unavailable during update. Reconnecting; the update will not be resubmitted.");
        schedulePoll();
      } else showError(error);
    }
  }

  async function refreshStatus(startPolling) {
    const data = await request("/status");
    if (typeof data.available !== "boolean" || typeof data.csrfToken !== "string" ||
        !("active" in data) || !("previous" in data) || !("currentJob" in data) || !("lastJob" in data)) throw invalidResponse();
    available = data.available;
    supervisorAvailable = data.supervisorUpdateAvailable === true;
    supervisorVersion = typeof data.supervisorVersion === "string" ? data.supervisorVersion : "";
    token = data.csrfToken;
    el("updatesSignIn").hidden = true;
    el("updatesShare").value = typeof data.share === "string" ? data.share : "";
    el("updatesShareCopy").disabled = !el("updatesShare").value;
    el("updatesActive").textContent = tuple(data.active) + ("supervisorVersion" in data
      ? ` · Supervisor: ${data.supervisorVersion || "Unknown"}` : "");
    el("updatesPrevious").textContent = tuple(data.previous);
    const observed = data.currentJob || data.lastJob;
    renderJob(observed);
    if (intent && intent.jobId && observed && observed.id === intent.jobId && terminal.has(observed.state)) saveIntent(null);
    if (!available) message(data.message || "Updates are unavailable because the supervisor is not running.");
    else if (intent && !intent.jobId) message("Update submission outcome is uncertain. Review the job status before taking further action; it will not be resubmitted.");
    else if (observed && !terminal.has(observed.state)) message("Update in progress. The application may temporarily restart.");
    else message("Ready to check for packages.");
    if (observed && !terminal.has(observed.state) && !intent) {
      saveIntent({idempotencyKey: "", jobId: observed.id});
    }
    renderControls();
    if (startPolling && intent && available) schedulePoll(true);
  }

  async function open() {
    init();
    stopPolling();
    attempts = 0;
    intent = readIntent();
    if (!intent) saveAuto(null);
    plan = null;
    available = false;
    token = "";
    el("updatesShare").value = "";
    el("updatesShareCopy").disabled = true;
    clearPackages();
    renderControls();
    message("Loading update status…");
    try {
      await refreshStatus(true);
      if (!intent && readAuto() && job && terminal.has(job.state)) await continueAuto(job);
    }
    catch (error) {
      showError(error);
      if (intent && (error.kind === "network" || error.kind === "unavailable")) {
        message("Application unavailable during update. Reconnecting; the update will not be resubmitted.");
        schedulePoll();
      }
    }
  }

  function review() {
    const item = selected();
    if (el("updatesApply").disabled || !item) return;
    plan = null;
    dialogOpener = "updatesApply";
    el("updatesConfirmText").textContent = item.type === "pair"
      ? `Install release ${item.version} (UI ${item.ui.version}, Backend ${item.backend.version})?`
      : `Install ${kindLabel(item.type)} version ${item.version}?`;
    el("updatesDialog").showModal();
    el("updatesCancel").focus();
  }
  async function apply() {
    if (busy) return;
    if (plan) {
      const auto = {done: []};
      if (!saveAuto(auto)) {
        message("Cannot save update recovery information. Update was not submitted.");
        return;
      }
      const item = plan[0];
      plan = null;
      el("updatesDialog").close();
      await start(item, auto);
      return;
    }
    const item = selected();
    if (!item || el("updatesApply").disabled) return;
    saveAuto(null);
    el("updatesDialog").close();
    await start(item, null);
  }
  async function start(item, auto) {
    if (!globalThis.crypto || typeof globalThis.crypto.getRandomValues !== "function") {
      saveAuto(null);
      message("Secure update submission is unavailable in this browser.");
      return;
    }
    const bytes = globalThis.crypto.getRandomValues(new Uint8Array(16));
    bytes[6] = (bytes[6] & 15) | 64;
    bytes[8] = (bytes[8] & 63) | 128;
    const hex = Array.from(bytes, byte => byte.toString(16).padStart(2, "0")).join("");
    const key = `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
    const pending = {idempotencyKey: key, type: item.type, version: item.version, checksum: item.checksum};
    if (!saveIntent(pending)) {
      saveAuto(null);
      message("Cannot save update recovery information. Update was not submitted.");
      return;
    }
    if (auto) {
      auto.done.push(stepId(item));
      saveAuto(auto);
    }
    busy = true;
    await submit(pending, false);
  }
  async function submit(pending, retry) {
    renderControls();
    message("Submitting update…");
    try {
      const data = await request("/apply", postOptions(pending));
      if (typeof data.jobId !== "string" || !data.job || data.job.id !== data.jobId || typeof data.job.state !== "string") throw invalidResponse();
      saveIntent({...pending, jobId: data.jobId});
      renderJob(data.job);
      message("Update submitted. The application may temporarily restart.");
      attempts = 0;
      schedulePoll(true);
    } catch (error) {
      if (!retry && (error.kind === "http" || error.kind === "auth")) {
        saveIntent(null);
        saveAuto(null);
      }
      if (error.kind === "network" || error.kind === "unavailable" || error.kind === "response") {
        message("Update submission outcome is uncertain. Reconnecting; it will not be resubmitted.");
        attempts = 0;
        schedulePoll();
      } else showError(error);
    } finally { busy = false; renderControls(); }
  }
  function init() {
    if (initialized) return;
    initialized = true;
    el("updatesShareCopy").addEventListener("click", () => {
      el("updatesShare").select();
      try {
        message(document.execCommand("copy") ? "SMB path copied." : "Copy the selected SMB path manually.");
      } catch {
        message("Copy the selected SMB path manually.");
      }
    });
    el("updatesCheck").addEventListener("click", check);
    el("updatesAll").addEventListener("click", updateAll);
    el("updatesPackage").addEventListener("change", describeSelection);
    el("updatesApply").addEventListener("click", review);
    el("updatesConfirm").addEventListener("click", apply);
    el("updatesCancel").addEventListener("click", () => { plan = null; el("updatesDialog").close(); });
    el("updatesDialog").addEventListener("keydown", event => {
      if (event.key === "Escape") {
        event.preventDefault();
        plan = null;
        el("updatesDialog").close();
      }
    });
    el("updatesDialog").addEventListener("close", () => el(dialogOpener).focus());
    el("updatesResolve").addEventListener("click", () => {
      if (el("updatesResolve").disabled) return;
      el("updatesResolveDialog").showModal();
      el("updatesResolveCancel").focus();
    });
    el("updatesResolveCancel").addEventListener("click", () => el("updatesResolveDialog").close());
    el("updatesResolveConfirm").addEventListener("click", async () => {
      if (el("updatesResolve").disabled || !intent || intent.jobId) return;
      stopPolling();
      busy = true;
      el("updatesResolveDialog").close();
      await submit(intent, true);
    });
    el("updatesResolveDialog").addEventListener("close", () => {
      if (!el("updatesResolve").hidden) el("updatesResolve").focus();
    });
  }
  return {open};
})();
