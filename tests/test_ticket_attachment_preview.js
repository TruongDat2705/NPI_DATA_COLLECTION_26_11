const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

let clickListener;
let errorListener;
let dialog;

function createElement(tagName) {
  const element = {
    tagName,
    children: [],
    dataset: {},
    listeners: {},
    addEventListener(name, callback) { this.listeners[name] = callback; },
    appendChild(child) { this.children.push(child); },
    replaceChildren(...children) { this.children = children; },
    showModal() { this.open = true; },
    close() { this.open = false; },
    querySelector(selector) {
      return this.elements?.[selector] || null;
    },
  };
  if (tagName === "dialog") {
    Object.defineProperty(element, "innerHTML", {
      set() {
        this.elements = {
          ".ticket-attachment-preview-title": createElement("strong"),
          ".ticket-attachment-preview-close": createElement("button"),
          ".ticket-attachment-preview-content": createElement("main"),
          ".ticket-attachment-download": createElement("a"),
        };
      },
    });
  }
  return element;
}

const document = {
  body: {appendChild(element) { dialog = element; }},
  addEventListener(name, callback) {
    if (name === "click") clickListener = callback;
    if (name === "error") errorListener = callback;
  },
  createElement,
  getElementById() { return dialog || null; },
};

const context = {document};
vm.createContext(context);
vm.runInContext(
  fs.readFileSync("static/js/ticket-attachments.js", "utf8"),
  context,
);

const inlineImage = context.ticketAttachmentMarkup({
  fileName: 'issue"<.png',
  url: "/file.png?x=1&y=2",
  viewUrl: "/preview",
  mimeType: "image/png",
});
assert.match(inlineImage, /ticket-attachment-thumbnail-image/);
assert.match(inlineImage, /src="\/file\.png\?x=1&amp;y=2"/);
assert.match(inlineImage, /alt="issue&quot;&lt;\.png"/);
assert.doesNotMatch(
  context.ticketAttachmentMarkup({
    fileName: "details.pdf",
    url: "/file.pdf",
    viewUrl: "/preview.pdf",
    mimeType: "application/pdf",
  }),
  /ticket-attachment-thumbnail-image/,
);
const unavailableMessage = {hidden: true};
const failedImage = {
  hidden: false,
  nextElementSibling: unavailableMessage,
  matches: selector => selector === ".ticket-attachment-thumbnail-image",
};
errorListener({target: failedImage});
assert.equal(failedImage.hidden, true);
assert.equal(unavailableMessage.hidden, false);

context.openTicketAttachmentPreview(
  "/preview",
  "/file.png",
  "issue.png",
  "image/png",
);
const preview = dialog.querySelector(".ticket-attachment-preview-content");
assert.equal(preview.children[0].tagName, "img");
assert.equal(preview.children[0].src, "/file.png");
assert.equal(dialog.querySelector(".ticket-attachment-download").href, "/file.png");
assert.equal(dialog.querySelector(".ticket-attachment-download").download, "issue.png");

preview.children[0].onerror();
assert.match(preview.textContent, /could not be loaded/i);

context.openTicketAttachmentPreview(
  "/preview.pdf",
  "/file.pdf",
  "details.pdf",
  "application/pdf",
);
assert.equal(preview.children[0].tagName, "iframe");
assert.equal(preview.children[0].src, "/preview.pdf");

const button = {
  dataset: {
    viewUrl: "/preview.png",
    fileUrl: "/file.png",
    fileName: "issue.png",
    mimeType: "image/png",
  },
};
clickListener({target: {closest: () => button}});
assert.equal(preview.children[0].src, "/file.png");

console.log("Ticket attachments preview images directly and keep a download fallback.");
