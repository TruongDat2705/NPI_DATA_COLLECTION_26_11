const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const root = path.join(__dirname, "..");
const stylesheet = "/static/css/product-refresh.css";
const pages = ["index.html", "admin.html", "login.html", "register.html"];

for (const page of pages) {
  const html = fs.readFileSync(path.join(root, "static", page), "utf8");
  const stylesheets = [...html.matchAll(/<link[^>]+rel="stylesheet"[^>]+href="([^"]+)"/g)]
    .map(match => match[1]);
  assert.equal(stylesheets.at(-1)?.split("?")[0], stylesheet, `${page} loads the shared refresh layer last`);
}

const css = fs.readFileSync(
  path.join(root, "static", "css", "product-refresh.css"),
  "utf8",
);
assert.match(css, /--npi-brand:\s*#243b53;/, "shared refresh keeps the original deep-blue brand");
assert.match(css, /--npi-brand-hover:\s*#1b2f43;/, "deep-blue hover state remains distinct");
assert.match(
  css,
  /body:has\(#mainNavigation\) \.top,\s*body:has\(\.admin-layout\) \.top \{[^}]*background: var\(--npi-brand\)/s,
  "application header uses the deep-blue brand surface",
);
assert.match(
  css,
  /body:has\(\.login-card\),\s*body:has\(\.register-card\) \{ background: var\(--npi-brand\); \}/,
  "authentication pages use the deep-blue brand backdrop",
);
assert.match(
  css,
  /body:has\(\.admin-layout\) \.tabs button\.on \{[^}]*background: var\(--npi-brand\)/s,
  "active administrator navigation uses the deep-blue brand surface",
);
assert.match(css, /admin-nav-group/, "administrator navigation is grouped");
assert.match(css, /request-history-layout/, "request history has a responsive split view");
assert.match(css, /@media \(max-width: 1000px\)/, "request history stacks on smaller screens");
for (const surface of [
  "#mainNavigation",
  ".admin-layout",
  ".login-card",
  ".register-card",
  ":focus-visible",
  "prefers-reduced-motion",
]) {
  assert.ok(css.includes(surface), `shared refresh covers ${surface}`);
}

console.log("Shared visual refresh covers all app entry pages and accessibility states.");
