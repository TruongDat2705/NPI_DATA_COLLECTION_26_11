const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

const elements = [];
let reopened = false;
class Element {
  constructor(tagName) {
    this.tagName = tagName;
    this.listeners = {};
    this.children = [];
    this.classList = {add() {}};
  }
  append(...children) { this.children.push(...children); }
  appendChild(child) { this.children.push(child); }
  addEventListener(name, callback) { this.listeners[name] = callback; }
  showModal() { this.open = true; }
  close() {
    this.open = false;
    this.listeners.close?.();
  }
  remove() { this.removed = true; }
}

const context = {
  document: {
    createElement(tagName) {
      const element = new Element(tagName);
      elements.push(element);
      return element;
    },
    body: {appendChild(element) { this.lastChild = element; }},
  },
  ownerCreate() { reopened = true; },
  findOwnerCreateButton() { return "create-button"; },
  E(value) { return String(value ?? ""); },
};

vm.createContext(context);
vm.runInContext(
  fs.readFileSync("static/js/combined-requests.js", "utf8"),
  context,
);

context.showRequestCreatedDialog("GRP-123");
const dialog = elements.find(element => element.tagName === "dialog");
assert.equal(dialog.open, true);
assert.equal(dialog.children[0].textContent, "Request created successfully");
assert.equal(dialog.children[1].textContent, "Request ID: GRP-123");
dialog.children[2].listeners.click();
assert.equal(dialog.removed, true);
assert.equal(reopened, true);

console.log("Request creation success opens a modal popup and Done closes it.");
