const registerForm = document.getElementById("registerForm");
    const displayNameInput = document.getElementById("displayName");
    const usernameInput = document.getElementById("username");
    const emailInput = document.getElementById("email");
    const passwordInput = document.getElementById("password");
    const confirmPasswordInput = document.getElementById("confirmPassword");
    const requestedRoleSelect = document.getElementById("requestedRole");
    const registerButton = document.getElementById("registerButton");
    const showPasswordButton = document.getElementById("showPasswordButton");
    const messageElement = document.getElementById("message");
    function showMessage(text, type = "error") {
      messageElement.textContent = text;
      messageElement.className = `message show ${type}`;
    }

    function clearMessage() {
      messageElement.textContent = "";
      messageElement.className = "message";
    }

    function setLoading(isLoading) {
      registerButton.disabled = isLoading;
      registerButton.textContent = isLoading
        ? "Registering..."
        : "Register";
    }

    showPasswordButton.addEventListener("click", () => {
      const passwordsAreHidden = passwordInput.type === "password";
      const newType = passwordsAreHidden ? "text" : "password";

      passwordInput.type = newType;
      confirmPasswordInput.type = newType;
      showPasswordButton.textContent = passwordsAreHidden ? "Hide" : "Show";
      showPasswordButton.setAttribute(
        "aria-label",
        passwordsAreHidden ? "Hide passwords" : "Show passwords"
      );
      passwordInput.focus();
    });

    registerForm.addEventListener("submit", async event => {
      event.preventDefault();
      clearMessage();

      const displayName = displayNameInput.value.trim();
      const username = usernameInput.value.trim();
      const email = emailInput.value.trim();
      const password = passwordInput.value;
      const confirmPassword = confirmPasswordInput.value;
      const requestedRole = requestedRoleSelect.value;

      if (!displayName) {
        showMessage("Please enter your display name.");
        displayNameInput.focus();
        return;
      }

      if (!username) {
        showMessage("Please enter your username.");
        usernameInput.focus();
        return;
      }

      if (!email || !emailInput.validity.valid) {
        showMessage("Please enter a valid email address.");
        emailInput.focus();
        return;
      }

      if (password.length < 10) {
        showMessage("Password must contain at least 10 characters.");
        passwordInput.focus();
        return;
      }

      if (password !== confirmPassword) {
        showMessage("Passwords do not match.");
        confirmPasswordInput.focus();
        return;
      }

      setLoading(true);

      try {
        const registerOptions = {
          method: "POST",
          credentials: "same-origin",
          headers: {
            "Content-Type": "application/json"
          },
          body: JSON.stringify({
            displayName,
            username,
            email,
            password,
            requestedRole
          })
        };
        const response = typeof csrfFetch === "function"
          ? await csrfFetch("/api/auth/register", registerOptions)
          : await fetch("/api/auth/register", registerOptions);

        let result = {};

        try {
          result = await response.json();
        } catch {
          result = {};
        }

        if (!response.ok) {
          showMessage(
            result.message || "Unable to register the account."
          );
          return;
        }

        showMessage(
          result.message || "Your account is waiting for Administrator approval.",
          "success"
        );
        registerForm.reset();
        registerForm.hidden = true;
      } catch (error) {
        showMessage(
          "Unable to connect to the server. Please check whether the application server is running."
        );
      } finally {
        setLoading(false);
      }
    });
