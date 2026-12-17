(async function () {
  "use strict";

  const badge = document.getElementById("appVersion");
  if (!badge) return;
  const versionPattern = /^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$/;
  const isVersion = (value) => typeof value === "string"
    && value.length <= 32 && versionPattern.test(value) && !/\s/.test(value);
  const requestedUI = new URL(document.currentScript.src).searchParams.get("ui");
  const loadedUI = isVersion(requestedUI) ? requestedUI : null;
  const prefix = loadedUI ? `UI v${loadedUI}` : "UI";
  badge.textContent = `${prefix} · Checking host version…`;
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 5000);
  try {
    const response = await fetch("/login", {
      method: "HEAD", cache: "no-store", signal: controller.signal,
    });
    if (!response.ok) throw new Error(`Version check returned HTTP ${response.status}.`);
    const ui = response.headers.get("X-NPI-UI");
    const backend = response.headers.get("X-NPI-Backend");
    if (!ui && !backend && !loadedUI) {
      badge.textContent = "Local development · Unversioned host";
      return;
    }
    if (!isVersion(ui) || !isVersion(backend)) throw new Error("Invalid host version headers.");
    if (ui === backend && (!loadedUI || loadedUI === ui)) {
      badge.textContent = `App v${ui}`;
      return;
    }
    badge.textContent = `UI v${loadedUI || ui} · Backend v${backend}`;
    if (loadedUI && loadedUI !== ui) badge.textContent += ` · Reload for UI v${ui}`;
    badge.title = "UI loaded in this page and Backend reported by the host at page load.";
  } catch (error) {
    badge.textContent = `${prefix} · Host version unavailable`;
    console.error("NPI version check failed:", error);
  } finally {
    clearTimeout(timeout);
  }
})();
