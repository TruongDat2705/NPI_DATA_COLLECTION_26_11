function escapeTicketAttachmentHtml(value) {
  return String(value ?? "").replaceAll("&", "&amp;").replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;").replaceAll('"', "&quot;").replaceAll("'", "&#039;");
}

function ticketAttachmentMarkup(file) {
  const fileName = String(file.fileName ?? "");
  const escapedName = escapeTicketAttachmentHtml(fileName);
  const fileUrl = escapeTicketAttachmentHtml(file.url);
  const mimeType = String(file.mimeType ?? "");
  const extension = fileName.includes(".")
    ? fileName.split(".").pop().toUpperCase()
    : "FILE";
  const preview = mimeType.startsWith("image/")
    ? `<span class="ticket-attachment-thumbnail"><img class="ticket-attachment-thumbnail-image" src="${fileUrl}" alt="${escapedName}"><span class="ticket-attachment-thumbnail-error" hidden>Preview unavailable</span></span>`
    : "";
  return `<div class="ticket-attachment-card"><span class="ticket-attachment-type">${escapeTicketAttachmentHtml(extension)}</span>${preview}<span class="ticket-attachment-name">${escapedName}</span><button class="ticket-attachment-open" type="button" data-view-url="${escapeTicketAttachmentHtml(file.viewUrl)}" data-file-url="${fileUrl}" data-file-name="${escapedName}" data-mime-type="${escapeTicketAttachmentHtml(mimeType)}">Open</button></div>`;
}

function openTicketAttachmentPreview(viewUrl, fileUrl, fileName, mimeType) {
  let dialog = document.getElementById("ticketAttachmentPreviewDialog");
  if (!dialog) {
    dialog = document.createElement("dialog");
    dialog.id = "ticketAttachmentPreviewDialog";
    dialog.className = "ticket-attachment-preview-dialog";
    dialog.innerHTML = `
      <header class="ticket-attachment-preview-header">
        <strong class="ticket-attachment-preview-title"></strong>
        <button type="button" class="ticket-attachment-preview-close">Close</button>
      </header>
      <main class="ticket-attachment-preview-content"></main>
      <a class="ticket-attachment-download">Download file</a>`;
    dialog.querySelector(".ticket-attachment-preview-close")
      .addEventListener("click", () => dialog.close());
    dialog.addEventListener("close", () => {
      dialog.querySelector(".ticket-attachment-preview-content").replaceChildren();
    });
    document.body.appendChild(dialog);
  }

  dialog.querySelector(".ticket-attachment-preview-title").textContent = fileName;
  const preview = dialog.querySelector(".ticket-attachment-preview-content");
  const download = dialog.querySelector(".ticket-attachment-download");
  download.href = fileUrl;
  download.download = fileName;
  if (mimeType.startsWith("image/")) {
    const image = document.createElement("img");
    image.src = fileUrl;
    image.alt = fileName;
    image.onerror = () => {
      preview.textContent = "Image preview could not be loaded. Download the file to view it.";
    };
    preview.replaceChildren(image);
  } else {
    const frame = document.createElement("iframe");
    frame.title = "File preview";
    frame.src = viewUrl;
    preview.replaceChildren(frame);
  }
  dialog.showModal();
}

document.addEventListener("click", event => {
  const button = event.target.closest?.(".ticket-attachment-open");
  if (!button) return;
  openTicketAttachmentPreview(
    button.dataset.viewUrl,
    button.dataset.fileUrl,
    button.dataset.fileName,
    button.dataset.mimeType,
  );
});

document.addEventListener("error", event => {
  const image = event.target;
  if (!image.matches?.(".ticket-attachment-thumbnail-image")) return;
  image.hidden = true;
  image.nextElementSibling.hidden = false;
}, true);
