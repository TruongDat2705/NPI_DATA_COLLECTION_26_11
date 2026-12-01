function escapeTicketAttachmentHtml(value) {
  return String(value ?? "").replaceAll("&", "&amp;").replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;").replaceAll('"', "&quot;").replaceAll("'", "&#039;");
}

function safeTicketAttachmentUrl(url) {
  const value = String(url ?? "").trim();
  if (
    !value
    || !value.startsWith("/")
    || value.startsWith("//")
    || value.startsWith("/\\")
    || /[\u0000-\u001F\u007F]/.test(value)
  ) {
    return "";
  }
  return value;
}

function ticketAttachmentMarkup(file) {
  const fileName = String(file.fileName ?? "");
  const escapedName = escapeTicketAttachmentHtml(fileName);
  const safeFileUrl = safeTicketAttachmentUrl(file.url);
  const safeViewUrl = safeTicketAttachmentUrl(file.viewUrl);
  const fileUrl = escapeTicketAttachmentHtml(safeFileUrl);
  const mimeType = String(file.mimeType ?? "");
  const extension = fileName.includes(".")
    ? fileName.split(".").pop().toUpperCase()
    : "FILE";
  const preview = mimeType.startsWith("image/") && safeFileUrl
    ? `<span class="ticket-attachment-thumbnail"><img class="ticket-attachment-thumbnail-image" src="${fileUrl}" alt="${escapedName}"><span class="ticket-attachment-thumbnail-error" hidden>Preview unavailable</span></span>`
    : "";
  return `<div class="ticket-attachment-card"><span class="ticket-attachment-type">${escapeTicketAttachmentHtml(extension)}</span>${preview}<span class="ticket-attachment-name">${escapedName}</span><button class="ticket-attachment-open" type="button" data-view-url="${escapeTicketAttachmentHtml(safeViewUrl)}" data-file-url="${fileUrl}" data-file-name="${escapedName}" data-mime-type="${escapeTicketAttachmentHtml(mimeType)}">Open</button></div>`;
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

  const safeViewUrl = safeTicketAttachmentUrl(viewUrl);
  const safeFileUrl = safeTicketAttachmentUrl(fileUrl);
  const safeMimeType = String(mimeType ?? "");
  dialog.querySelector(".ticket-attachment-preview-title").textContent = fileName;
  const preview = dialog.querySelector(".ticket-attachment-preview-content");
  const download = dialog.querySelector(".ticket-attachment-download");
  if (safeFileUrl) {
    download.hidden = false;
    download.href = safeFileUrl;
    download.download = fileName;
  } else {
    download.hidden = true;
    download.removeAttribute?.("href");
    download.href = "";
  }
  if (safeMimeType.startsWith("image/")) {
    if (safeFileUrl) {
      const image = document.createElement("img");
      image.src = safeFileUrl;
      image.alt = fileName;
      image.onerror = () => {
        preview.textContent = "Image preview could not be loaded. Download the file to view it.";
      };
      preview.replaceChildren(image);
    } else {
      preview.replaceChildren();
      preview.textContent = "Image preview could not be loaded.";
    }
  } else if (safeViewUrl) {
    const frame = document.createElement("iframe");
    frame.title = "File preview";
    frame.src = safeViewUrl;
    preview.replaceChildren(frame);
  } else {
    preview.replaceChildren();
    preview.textContent = "Preview unavailable.";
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
