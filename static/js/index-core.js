function formatRole(roleCode) {
  const roleNames = {
    ADMIN: "Administrator",
    OWNER: "Project Owner",
    OPERATOR: "Operator",
  };

  return roleNames[roleCode]
    || roleCode
    || "";
}


function roleCodeToView(roleCode) {
  return {ADMIN:"admin",OWNER:"owner",OPERATOR:"operator"}[roleCode] || null;
}

function setCountBadge(id, count) {
  const badge = document.getElementById(id);
  if (!badge) return;
  const value = Number(count) || 0;
  badge.textContent = value > 99 ? "99+" : String(value);
  badge.hidden = value <= 0;
}

function isCountBadgeDismissed(key) {
  try {
    return window.sessionStorage.getItem(`dismissed-count:${key}`) === "1";
  } catch (error) {
    console.error("Unable to read dismissed count badge state.", error);
    return false;
  }
}

function dismissCountBadge(key, badge) {
  try {
    window.sessionStorage.setItem(`dismissed-count:${key}`, "1");
  } catch (error) {
    console.error("Unable to save dismissed count badge state.", error);
  }
  if (badge) badge.hidden = true;
}

async function refreshWorkflowTabCounts() {
  const buttons = [...document.querySelectorAll("#roleNav [data-count-for]")];
  if (!buttons.length) return;
  try {
    const result = await fetchJson("/api/request-counts", {cache: "no-store"});
    buttons.forEach(button => {
      const key = button.dataset.countFor;
      const count = key === "TOTAL"
        ? result.total
        : result.counts?.[key] || 0;
      const badge = button.querySelector(".count-badge");
      if (!badge) return;
      badge.textContent = Number(count) > 99 ? "99+" : String(Number(count) || 0);
      badge.hidden = Number(count) <= 0;
    });
  } catch (error) {
    console.error("Unable to load request-tab counts.", error);
  }
}

async function refreshMyTicketCount() {
  try {
    const result = await fetchJson("/api/tickets", {cache: "no-store"});
    const badge = document.getElementById("myTicketsTabCount");
    if (badge) {
      const count = Number(result.openCount) || 0;
      badge.textContent = count > 99 ? "99+" : String(count);
      badge.hidden = count <= 0
        || document.getElementById("requestTicketDialog")?.open === true
        || isCountBadgeDismissed("request-tickets");
    }
  } catch (error) {
    console.error("Unable to load ticket-tab count.", error);
  }
}

async function refreshUserManagementCount() {
  try {
    const result = await fetchJson("/api/admin/work-queue-counts", {
      cache: "no-store",
    });
    const badge = document.getElementById("userManagementCount");
    if (!badge) return;
    const total = (
      Number(result.pendingUsers || 0)
      + Number(result.pendingAccountChanges || 0)
      + Number(result.openTickets || 0)
    );
    badge.textContent = total > 99 ? "99+" : String(total);
    badge.hidden = total <= 0;
  } catch (error) {
    console.error("Unable to load User Management count.", error);
  }
}

async function loadCurrentUser() {
  try {
    const response = await fetch(
      "/api/me",
      {
        credentials: "same-origin",
        cache: "no-store",
      }
    );

    if (response.status === 401) {
      window.location.replace("/login");
      return false;
    }

    const result = await response.json();

    if (
      !response.ok
      || !result.user
    ) {
      window.location.replace("/login");
      return false;
    }

    currentUser = result.user;
    if (result.csrfToken && typeof setCsrfToken === "function") {
      setCsrfToken(result.csrfToken);
    }

    const roleDashboardTab = document.getElementById("roleDashboardTab");
    if (roleDashboardTab) {
      roleDashboardTab.classList.remove("hide");
    }

    document.getElementById(
      "currentUserName"
    ).textContent = (
      currentUser.displayName
      || currentUser.username
      || "User"
    );

    document.getElementById(
      "currentUserRole"
    ).textContent = formatRole(
      currentUser.role
    );

    role = roleCodeToView(
      currentUser.role
    );

    if (
      currentUser.role === "OWNER"
      || currentUser.role === "OPERATOR"
    ) {
      document.getElementById("requestTicketButton")
        ?.classList.remove("hide");
    }

    const userManagementButton = document.getElementById("userManagementButton");
    if (userManagementButton && currentUser.role === "ADMIN" && !currentUser.mustChangePassword) {
      userManagementButton.classList.remove("hide");
      refreshUserManagementCount();
      window.setInterval(refreshUserManagementCount, 60000);
      document.getElementById("workspaceAdminButton")?.classList.remove("hide");
    }

    const userArea = document.querySelector(".user-area");
    const accountMenu = document.getElementById("accountMenu");
    const logoutButton = document.getElementById("logoutButton");
    if (!currentUser.mustChangePassword) {
      initializeNotifications();
    }
    if (userArea && accountMenu && logoutButton) {
      try {
        initializeAccountMenu();
        document.getElementById("profileDisplayName").value =
          currentUser.displayName || "";
        document.getElementById("profileUsername").value =
          currentUser.username || "";
        document.getElementById("profileEmail").value =
          currentUser.email || "";
        if (!currentUser.mustChangePassword) {
          loadNotifications();
          refreshMyTicketCount();
          window.setInterval(loadNotifications, 60000);
          window.setInterval(refreshMyTicketCount, 60000);
          window.setInterval(refreshWorkflowTabCounts, 60000);
        }
      } catch (error) {
        console.error("Unable to initialize account controls.", error);
      }
    }

    if (currentUser.mustChangePassword) {
      const dialog = document.getElementById("profileDialog");
      const feedback = document.getElementById("passwordChangeFeedback");
      document.getElementById("profileDialogCloseButton")?.classList.add("hide");
      document.getElementById("profileChangeForm")?.classList.add("hide");
      if (feedback) {
        feedback.textContent = "You must change your temporary password before continuing.";
        feedback.className = "system-message";
      }
      if (dialog && !dialog.dataset.mustChangeBound) {
        dialog.dataset.mustChangeBound = "1";
        dialog.addEventListener("cancel", event => {
          if (currentUser?.mustChangePassword) {
            event.preventDefault();
          }
        });
      }
      if (dialog && !dialog.open) {
        dialog.showModal();
      }
      const passwordDetails = dialog?.querySelector("details.profile-password");
      if (passwordDetails) {
        passwordDetails.open = true;
        if (!passwordDetails.dataset.mustChangeBound) {
          passwordDetails.dataset.mustChangeBound = "1";
          passwordDetails.addEventListener("toggle", () => {
            if (currentUser?.mustChangePassword && !passwordDetails.open) {
              passwordDetails.open = true;
            }
          });
        }
      }
      document.getElementById("currentPassword")?.focus();
      return true;
    }

    applyRoleUI();
    loadRoleDashboard();

    return true;
  } catch (error) {
    console.error("Unable to load current user.", error);
    document.getElementById(
      "currentUserName"
    ).textContent = "Unable to load user";

    document.getElementById(
      "currentUserRole"
    ).textContent = "";

    return false;
  }
}


function initializeAccountMenu() {
  const trigger = document.getElementById("accountMenuButton");
  const menu = document.getElementById("accountMenu");
  if (!trigger || !menu) return;

  const setOpen = open => {
    menu.hidden = !open;
    trigger.setAttribute("aria-expanded", String(open));
  };

  trigger.addEventListener("click", () => {
    setOpen(menu.hidden);
  });
  menu.addEventListener("click", event => {
    if (event.target.closest(
      "#userManagementButton, #profileButton, #logoutButton"
    )) {
      setOpen(false);
    }
  });
  document.addEventListener("click", event => {
    if (!event.target.closest(".account-menu")) setOpen(false);
  });
  document.addEventListener("keydown", event => {
    if (event.key === "Escape" && !menu.hidden) {
      setOpen(false);
      trigger.focus();
    }
  });
}


async function openProfileDialog() {
  const dialog = document.getElementById("profileDialog");
  const mustChange = Boolean(currentUser?.mustChangePassword);
  document.getElementById("profileDialogCloseButton")?.classList.toggle("hide", mustChange);
  document.getElementById("profileChangeForm")?.classList.toggle("hide", mustChange);
  if (!mustChange) {
    try {
      const me = await fetchJson("/api/me", {cache: "no-store"});
      if (me?.user) {
        currentUser = me.user;
        const displayEl = document.getElementById("profileDisplayName");
        const usernameEl = document.getElementById("profileUsername");
        const emailEl = document.getElementById("profileEmail");
        if (displayEl) displayEl.value = currentUser.displayName || "";
        if (usernameEl) usernameEl.value = currentUser.username || "";
        if (emailEl) emailEl.value = currentUser.email || "";
        const nameEl = document.getElementById("currentUserName");
        if (nameEl) {
          nameEl.textContent = currentUser.displayName || currentUser.username || "";
        }
      }
    } catch (error) {
      console.error("Unable to refresh current user profile.", error);
    }
  }
  if (dialog && !dialog.open) dialog.showModal();
  if (!currentUser?.mustChangePassword) {
    await loadAccountChangeRequestStatus();
  }
}

async function loadAccountChangeRequestStatus(preserveFeedback = false) {
  try {
    const result = await fetchJson("/api/auth/account-change-request", {
      cache: "no-store",
    });
    const item = result.request;
    const pending = item?.status === "PENDING";
    const isAdmin = currentUser?.role === "ADMIN";
    document.getElementById("cancelAccountChangeButton")?.classList.toggle("hide", !pending);
    const deleteBtn = document.getElementById("deleteOwnAccountButton");
    if (deleteBtn) {
      deleteBtn.disabled = pending && (!isAdmin || item.request_type === "ACCOUNT_DELETION");
    }
    const submitBtn = document.querySelector("#profileChangeForm button[type='submit']");
    if (submitBtn) {
      submitBtn.disabled = pending && !isAdmin;
      submitBtn.textContent = isAdmin ? "Save Profile" : "Submit Profile Change";
    }
    ["profileDisplayName", "profileUsername", "profileEmail"].forEach(id => {
      const input = document.getElementById(id);
      if (input) input.disabled = pending && !isAdmin;
    });
    const feedback = document.getElementById("profileFeedback");
    if (feedback && !preserveFeedback) {
      if (item?.status === "PENDING") {
        feedback.textContent = "Your account change request is pending Administrator review.";
        feedback.className = "system-message";
      } else if (item?.status === "APPROVED") {
        feedback.textContent = item.review_note
          ? `Your latest account change request was approved. Note: ${item.review_note}`
          : "Your latest account change request was approved.";
        feedback.className = "system-message";
      } else if (item?.status === "REJECTED") {
        feedback.textContent = item.review_note
          ? `Your latest account change request was rejected. Reason: ${item.review_note}`
          : "Your latest account change request was rejected.";
        feedback.className = "system-message";
      } else {
        feedback.textContent = "";
        feedback.className = "hide";
      }
    }
  } catch (error) {
    console.error("Unable to load account change status.", error);
  }
}

document.getElementById("profileChangeForm")?.addEventListener("submit", async event => {
  event.preventDefault();
  const form = event.currentTarget;
  const submit = form.querySelector("button[type='submit']");
  const feedback = document.getElementById("profileFeedback");
  submit.disabled = true;
  feedback.className = "hide";
  try {
    const result = await fetchJson("/api/auth/profile-change-request", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({
        displayName: document.getElementById("profileDisplayName").value.trim(),
        username: document.getElementById("profileUsername").value.trim(),
        email: document.getElementById("profileEmail").value.trim(),
      }),
    });
    if (result.profile) {
      currentUser.displayName = result.profile.display_name;
      currentUser.username = result.profile.username;
      currentUser.email = result.profile.email;
      document.getElementById("currentUserName").textContent =
        result.profile.display_name || result.profile.username;
    }
    feedback.textContent = result.message;
    feedback.className = "system-message";
  } catch (error) {
    feedback.textContent = error.message;
    feedback.className = "system-message";
  } finally {
    submit.disabled = false;
    await loadAccountChangeRequestStatus(true);
  }
});

document.getElementById("passwordChangeForm")?.addEventListener("submit", async event => {
  event.preventDefault();
  const form = event.currentTarget;
  const submit = form.querySelector("button[type='submit']");
  const feedback = document.getElementById("passwordChangeFeedback");
  const currentPassword = document.getElementById("currentPassword").value;
  const newPassword = document.getElementById("newPassword").value;
  const confirmPassword = document.getElementById("confirmNewPassword").value;
  feedback.className = "hide";
  if (newPassword !== confirmPassword) {
    feedback.textContent = "New password and confirmation do not match.";
    feedback.className = "system-message";
    return;
  }
  submit.disabled = true;
  try {
    const result = await fetchJson("/api/auth/change-password", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({currentPassword, newPassword, confirmPassword}),
    });
    form.reset();
    feedback.textContent = result.message;
    feedback.className = "system-message";
    if (currentUser?.mustChangePassword) {
      currentUser.mustChangePassword = false;
      window.location.reload();
    }
  } catch (error) {
    feedback.textContent = error.message;
    feedback.className = "system-message";
  } finally {
    submit.disabled = false;
  }
});

async function cancelAccountChangeRequest() {
  try {
    const result = await fetchJson("/api/auth/account-change-request/cancel", {
      method: "POST",
    });
    document.getElementById("profileFeedback").textContent = result.message;
    document.getElementById("profileFeedback").className = "system-message";
    await loadAccountChangeRequestStatus(true);
  } catch (error) {
    document.getElementById("profileFeedback").textContent = error.message;
    document.getElementById("profileFeedback").className = "system-message";
  }
}

async function deleteOwnAccount() {
  if (
    !window.confirm(
      "Send an account deletion request to an Administrator?\n\n"
      + "Your account will remain active unless an Administrator approves it."
    )
  ) {
    return;
  }

  const password = window.prompt("Enter your current password to confirm this request:");
  if (password === null) {
    return;
  }
  if (!password) {
    window.alert("Your current password is required.");
    return;
  }

  try {
    const deleteOptions = {
      method: "POST",
      credentials: "same-origin",
      headers: {
        "Content-Type": "application/json",
      },
      body: JSON.stringify({ password }),
    };
    const response = typeof csrfFetch === "function"
      ? await csrfFetch("/api/auth/delete-account", deleteOptions)
      : await fetch("/api/auth/delete-account", deleteOptions);
    const result = await response.json();
    if (!response.ok) {
      throw new Error(result.message || "Unable to delete the account.");
    }

    document.getElementById("profileFeedback").textContent = result.message;
    document.getElementById("profileFeedback").className = "system-message";
    await loadAccountChangeRequestStatus(true);
  } catch (error) {
    window.alert(error.message);
  }
}

function initializeNotifications() {
  const button = document.getElementById("notificationButton");
  const widget = document.getElementById("notificationWidget");
  if (!button || !widget) return;
  button.addEventListener("click", toggleNotifications);
  document.addEventListener("click", event => {
    if (!widget.contains(event.target)) {
      closeNotifications();
    }
  });
  document.addEventListener("keydown", event => {
    if (
      event.key === "Escape"
      && !document.getElementById("notificationPanel")?.hidden
    ) {
      closeNotifications();
      button.focus();
    }
  });
}

async function loadNotifications() {
  const button = document.getElementById("notificationButton");
  if (!button) return;
  try {
    const data = await fetchJson("/api/notifications", {
      cache: "no-store",
    });
    const unread = Number(data.unreadCount || 0);
    button.textContent = unread
      ? `Notifications (${unread})`
      : "Notifications";
    const list = document.getElementById("notificationList");
    if (!list) return;
    const notifications = data.notifications || [];
    list.innerHTML = notifications.length
      ? notifications.map(item => `
          <button
            type="button"
            data-notification-id="${Number(item.notification_id)}"
            data-notification-type="${escapeHtml(item.notification_type || "")}"
            data-request-id="${escapeHtml(item.request_id || "")}"
            data-request-group-id="${escapeHtml(item.request_group_id || "")}"
            data-ticket-id="${escapeHtml(item.ticket_id || "")}"
            onclick="openNotification(this)"
            style="display:block;width:100%;margin-top:8px;text-align:left;white-space:normal;${item.is_read ? "opacity:.7" : "border-left:4px solid var(--npi-brand)"}"
          >
            <b>${escapeHtml(item.title)}</b>
            <div>${escapeHtml(item.message)}</div>
            <small>${escapeHtml(formatActivityDate(item.created_at_utc))}</small>
          </button>
        `).join("")
      : '<div class="empty">No notifications yet.</div>';
  } catch (error) {
    console.error("Unable to load notifications.", error);
  }
}

function formatActivityDate(value) {
  if (!value) return "";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? String(value) : date.toLocaleString();
}

async function toggleNotifications() {
  const panel = document.getElementById("notificationPanel");
  const button = document.getElementById("notificationButton");
  if (!panel || !button) return;
  const open = panel.hidden;
  panel.hidden = !open;
  button.setAttribute("aria-expanded", String(open));
  if (open) await loadNotifications();
}

function closeNotifications() {
  const panel = document.getElementById("notificationPanel");
  const button = document.getElementById("notificationButton");
  if (!panel || !button) return;
  panel.hidden = true;
  button.setAttribute("aria-expanded", "false");
}

async function openNotification(button) {
  const notificationId = Number(button.dataset.notificationId);
  if (!Number.isInteger(notificationId) || notificationId <= 0) return;
  const requestId = button.dataset.requestId;
  const requestGroupId = button.dataset.requestGroupId;
  const ticketId = button.dataset.ticketId;
  const notificationType = String(button.dataset.notificationType || "").trim().toUpperCase();
  try {
    await fetchJson(`/api/notifications/${notificationId}/read`, {
      method: "POST",
    });
    await loadNotifications();
    closeNotifications();
    if (ticketId || notificationType.startsWith("REQUEST_TICKET_")) {
      if (role === "admin") {
        window.location.href = "/admin#tickets";
      } else {
        await openRequestTicketDialog(ticketId);
      }
      return;
    }
    if (notificationType === "ACCOUNT_REGISTERED") {
      if (role === "admin") {
        window.location.href = "/admin#users";
      }
      return;
    }
    if (notificationType === "ACCOUNT_CHANGE_REQUESTED") {
      if (role === "admin") {
        window.location.href = "/admin#accountChanges";
      }
      return;
    }
    if (
      notificationType === "ACCOUNT_CHANGE_APPROVED"
      || notificationType === "ACCOUNT_CHANGE_REJECTED"
    ) {
      await openProfileDialog();
      return;
    }
    if (requestGroupId) {
      if (typeof renderRoleNav === "function") {
        dashboardRequestSelection = {groupId: requestGroupId, status: ""};
        mainTab("workflow", document.getElementById("workflowTab"), "history");
      } else {
        mainTab("workflow", document.getElementById("workflowTab"));
        await openRequestGroup(requestGroupId);
      }
    } else if (requestId) {
      mainTab("workflow", document.getElementById("workflowTab"), "notification");
      await openRequest(requestId, "notification");
    }
  } catch (error) {
    alert(error.message);
  }
}

async function markAllNotificationsRead() {
  try {
    await fetchJson("/api/notifications/read-all", {
      method: "POST",
    });
    await loadNotifications();
  } catch (error) {
    alert(error.message);
  }
}

async function openRequestTicketDialog(ticketId = "") {
  const dialog = document.getElementById("requestTicketDialog");
  if (!dialog) return;
  dismissCountBadge("request-tickets", document.getElementById("myTicketsTabCount"));
  if (!dialog.open) dialog.showModal();
  await loadMyTickets();
  if (ticketId) openTicketDetails(ticketId);
}

function closeRequestTicketDialog() {
  document.getElementById("requestTicketDialog")?.close();
}

async function loadMyTickets() {
  const list = document.getElementById("myTicketList");
  if (!list) return;
  try {
    const data = await fetchJson("/api/tickets", {
      cache: "no-store",
    });
    const tickets = data.tickets || [];
    list.innerHTML = tickets.length
      ? tickets.map(ticket => `
          <article class="card">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:12px">
              <div><b>${escapeHtml(ticket.subject)}</b><div class="secondary">${escapeHtml(ticket.ticket_id)} · ${escapeHtml(formatActivityDate(ticket.created_at_utc))}</div></div>
              <div style="display:flex;align-items:center;gap:8px">
                <span class="tag">${escapeHtml(ticket.status)}</span>
                <button type="button" data-ticket-id="${escapeHtml(ticket.ticket_id)}" aria-expanded="false" onclick="toggleTicketDetails(this)">Open</button>
              </div>
            </div>
            <div id="ticketDetails-${escapeHtml(ticket.ticket_id)}" hidden>
              <p>${escapeHtml(ticket.message)}</p>
              ${ticket.attachments?.length ? `<div class="ticket-attachments"><b>Attachments</b>${ticket.attachments.map(ticketAttachmentMarkup).join("")}</div>` : ""}
              ${ticket.admin_response ? `<div class="system-message"><b>Admin response</b><br>${escapeHtml(ticket.admin_response)}</div>` : '<div class="muted">No Administrator response yet.</div>'}
            </div>
          </article>
        `).join("")
      : '<div class="empty">You have not sent any tickets yet.</div>';
  } catch (error) {
    list.innerHTML = `<div class="system-message">${escapeHtml(error.message)}</div>`;
  }
}

function toggleTicketDetails(button) {
  const details = document.getElementById(`ticketDetails-${button.dataset.ticketId}`);
  if (!details) return;
  details.hidden = !details.hidden;
  button.textContent = details.hidden ? "Open" : "Close";
  button.setAttribute("aria-expanded", String(!details.hidden));
}

function openTicketDetails(ticketId) {
  const button = [...document.querySelectorAll("#myTicketList [data-ticket-id]")]
    .find(item => item.dataset.ticketId === ticketId);
  if (button && button.getAttribute("aria-expanded") !== "true") {
    toggleTicketDetails(button);
  }
}

const ticketAttachmentInput = document.getElementById("ticketAttachments");
const ticketAttachmentList = document.getElementById("ticketAttachmentList");
const selectedTicketAttachments = [];

function renderSelectedTicketAttachments() {
  if (!ticketAttachmentList) return;
  ticketAttachmentList.replaceChildren();
  for (const [index, file] of selectedTicketAttachments.entries()) {
    const item = document.createElement("li");
    const name = document.createElement("span");
    name.textContent = `${file.name} (${(file.size / (1024 * 1024)).toFixed(2)} MB)`;
    const removeButton = document.createElement("button");
    removeButton.type = "button";
    removeButton.textContent = "Remove";
    removeButton.setAttribute("aria-label", `Remove ${file.name}`);
    removeButton.addEventListener("click", () => {
      selectedTicketAttachments.splice(index, 1);
      renderSelectedTicketAttachments();
    });
    item.append(name, removeButton);
    ticketAttachmentList.append(item);
  }
}

ticketAttachmentInput?.addEventListener("change", () => {
  const file = ticketAttachmentInput.files[0];
  const feedback = document.getElementById("ticketFormMessage");
  ticketAttachmentInput.value = "";
  if (!file) return;
  if (selectedTicketAttachments.length >= 5) {
    feedback.textContent = "You can attach up to 5 files.";
    feedback.className = "system-message";
    return;
  }
  if (file.size > 10 * 1024 * 1024) {
    feedback.textContent = `${file.name} exceeds the 10 MB file limit.`;
    feedback.className = "system-message";
    return;
  }
  selectedTicketAttachments.push(file);
  renderSelectedTicketAttachments();
  feedback.className = "hide";
});

document.getElementById("requestTicketForm")?.addEventListener("submit", async event => {
  event.preventDefault();
  const form = event.currentTarget;
  const submitButton = form.querySelector('button[type="submit"]');
  const feedback = document.getElementById("ticketFormMessage");
  submitButton.disabled = true;
  feedback.className = "hide";
  try {
    const formData = new FormData();
    formData.append("subject", document.getElementById("ticketSubject").value.trim());
    formData.append("message", document.getElementById("ticketMessage").value.trim());
    for (const file of selectedTicketAttachments) {
      formData.append("attachments", file);
    }
    const result = await fetchJson("/api/tickets", {
      method: "POST",
      body: formData,
    });
    form.reset();
    selectedTicketAttachments.length = 0;
    renderSelectedTicketAttachments();
    feedback.textContent = `${result.message} Ticket ${result.ticketId}.`;
    feedback.className = "system-message";
    await Promise.all([loadMyTickets(), loadNotifications()]);
  } catch (error) {
    feedback.textContent = error.message;
    feedback.className = "system-message";
  } finally {
    submitButton.disabled = false;
  }
});


async function signOut() {
  const logoutButton = document.getElementById(
    "logoutButton"
  );

  logoutButton.disabled = true;
  logoutButton.textContent = "Logging Out...";

  try {
    const logoutOptions = {
      method: "POST",
      credentials: "same-origin",
      headers: {
        "Content-Type": "application/json",
      },
    };
    const response = typeof csrfFetch === "function"
      ? await csrfFetch("/api/auth/logout", logoutOptions)
      : await fetch("/api/auth/logout", logoutOptions);

    if (!response.ok) {
      throw new Error(
        "Unable to log out."
      );
    }

    window.location.replace("/login");
  } catch (error) {
    alert(error.message);

    logoutButton.disabled = false;
    logoutButton.textContent = "Log Out";
  }
}


function applyRoleUI() {
  if(!document.getElementById("workflow").classList.contains("hide")) renderRoleNav();
}
function mainTab(
  sectionId,
  button,
  workflowAction = ""
) {
  closeRequestDrawer();
  requestDetailSequence++;
  workspaceListSequence++;
  workspaceDashboardSequence++;
  document
    .querySelectorAll(
      "#workspaceContent > section"
    )
    .forEach(section => {
      section.classList.add("hide");
    });

  document
    .getElementById(sectionId)
    .classList.remove("hide");

  document
    .querySelectorAll(
      "#mainNavigation button"
    )
    .forEach(tabButton => {
      tabButton.classList.remove("on");
      tabButton.removeAttribute("aria-current");
    });

  button.classList.add("on");
  button.setAttribute("aria-current", "page");

  if (sectionId === "workflow") {
    renderRoleNav(workflowAction);
  }
}
