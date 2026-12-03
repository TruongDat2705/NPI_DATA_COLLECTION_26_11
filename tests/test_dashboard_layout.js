const assert = require("node:assert/strict");
const fs = require("node:fs");
const css = fs.readFileSync("static/css/product-refresh.css", "utf8");

function rule(selector) {
  const escaped = selector.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const match = css.match(new RegExp(escaped + "\\s*\\{([^}]+)\\}"));
  assert.ok(match, `Missing final-layer rule: ${selector}`);
  return match[1];
}

// The dashboard ID must beat the older desktop card selector.
const welcome = rule("body.workspace-app:has(#mainNavigation) #dashboard .dashboard-welcome");
assert.match(welcome, /border:\s*0(?:;|$)/);
assert.match(welcome, /background:\s*none(?:;|$)/);
assert.match(welcome, /display:\s*flex(?:;|$)/);
assert.match(welcome, /flex-wrap:\s*wrap(?:;|$)/);
assert.match(welcome, /justify-content:\s*space-between(?:;|$)/);
assert.match(welcome, /max-width:\s*none(?:;|$)/);
assert.match(welcome, /margin:\s*0 0 16px(?:;|$)/);

const queueHeading = rule("body.workspace-app:has(#mainNavigation) .dashboard-action-queue h3");
assert.match(queueHeading, /margin:\s*0 0 12px(?:;|$)/);
const actions = rule("body.workspace-app:has(#mainNavigation) .dashboard-quick-actions");
assert.match(actions, /justify-content:\s*flex-end(?:;|$)/);

const topHeader = rule("body.workspace-app:has(#mainNavigation) .top");
assert.match(topHeader, /z-index:\s*30(?:;|$)/);
const sideNav = rule("body.workspace-app:has(#mainNavigation) #mainNavigation");
assert.match(sideNav, /position:\s*static(?:;|$)/);
assert.match(sideNav, /z-index:\s*auto(?:;|$)/);
