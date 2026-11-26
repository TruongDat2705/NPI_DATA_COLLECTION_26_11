const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

const source = fs.readFileSync(
  "static/js/index-state.js",
  "utf8"
);
const escaped = vm.runInNewContext(
  `${source}\nE(value)`,
  { value: `<img src=x onerror="alert('x')">&` }
);

assert.equal(
  escaped,
  "&lt;img src=x onerror=&quot;alert(&#39;x&#39;)&quot;&gt;&amp;"
);
assert.equal(
  vm.runInNewContext(`${source}\nE(null)`),
  ""
);

const injectedValue = `'); throw new Error("unexpected execution")// & <`;
const htmlEncodedLiteral = vm.runInNewContext(
  `${source}\nJ(value)`,
  { value: injectedValue }
);
const javascriptLiteral = htmlEncodedLiteral.replace(
  /&(amp|lt|gt|quot|#39);/g,
  entity => ({
    "&amp;": "&",
    "&lt;": "<",
    "&gt;": ">",
    "&quot;": '"',
    "&#39;": "'",
  })[entity]
);
assert.equal(
  vm.runInNewContext(javascriptLiteral),
  injectedValue
);
