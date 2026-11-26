const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

const elements = [];
class Element {
  constructor(tagName) {
    this.tagName = tagName;
    this.listeners = {};
    this.children = [];
    this.attributes = {};
    this.classList = {add() {}};
  }
  append(...children) { this.children.push(...children); }
  appendChild(child) { this.children.push(child); }
  addEventListener(name, callback) { this.listeners[name] = callback; }
  setAttribute(name, value) { this.attributes[name] = value; }
  focus() { this.focused = true; }
  select() { this.selected = true; }
  showModal() { this.open = true; }
  close() {
    this.open = false;
    this.listeners.close?.();
  }
  remove() { this.removed = true; }
}

let copiedText = "";
const context = {
  document: {
    createElement(tagName) {
      const element = new Element(tagName);
      elements.push(element);
      return element;
    },
    body: {appendChild(element) { this.lastChild = element; }},
    addEventListener() {},
  },
  navigator: {clipboard: {async writeText(value) { copiedText = value; }}},
  window: {setInterval() {}},
  location: {hash: ""},
  console,
};
vm.createContext(context);
vm.runInContext(fs.readFileSync("static/js/admin.js", "utf8"), context);

async function main() {
  context.showTemporaryPasswordDialog("operator2", "temporary-secret");
  const dialog = elements.find(element => element.tagName === "dialog");
  const input = elements.find(element => element.tagName === "input");
  const copyButton = elements.find(element => element.textContent === "Copy password");
  assert.equal(dialog.open, true);
  assert.equal(input.value, "temporary-secret");
  assert.equal(input.readOnly, true);
  assert.equal(input.selected, true);
  input.listeners.click();
  assert.equal(input.selected, true);
  await copyButton.listeners.click();
  assert.equal(copiedText, "temporary-secret");
  assert.equal(elements.find(element => element.className === "admin-password-feedback").textContent, "Password copied.");
  dialog.close();
  assert.equal(dialog.removed, true);

  console.log("Reset password popup allows selection and copying.");
}

main().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
