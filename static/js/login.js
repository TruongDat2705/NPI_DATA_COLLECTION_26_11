const loginForm = document.getElementById(
      "loginForm"
    );

    const usernameInput = document.getElementById(
      "username"
    );

    const passwordInput = document.getElementById(
      "password"
    );

    const signInButton = document.getElementById(
      "signInButton"
    );

    const showPasswordButton =
      document.getElementById(
        "showPasswordButton"
      );

    const messageElement = document.getElementById(
      "message"
    );
    function showMessage(
      text,
      type = "error"
    ) {
      messageElement.textContent = text;

      messageElement.className = (
        `message show ${type}`
      );
    }

    function clearMessage() {
      messageElement.textContent = "";
      messageElement.className = "message";
    }

    function setLoading(isLoading) {
      signInButton.disabled = isLoading;

      signInButton.textContent = isLoading
        ? "Signing In..."
        : "Sign In";
    }

    showPasswordButton.addEventListener(
      "click",
      () => {
        const passwordIsHidden = (
          passwordInput.type === "password"
        );

        passwordInput.type = passwordIsHidden
          ? "text"
          : "password";

        showPasswordButton.textContent =
          passwordIsHidden
            ? "Hide"
            : "Show";

        showPasswordButton.setAttribute(
          "aria-label",
          passwordIsHidden
            ? "Hide password"
            : "Show password"
        );

        passwordInput.focus();
      }
    );

    loginForm.addEventListener(
      "submit",
      async event => {
        event.preventDefault();
        clearMessage();

        const username = (
          usernameInput.value.trim()
        );

        const password = (
          passwordInput.value
        );

        if (!username) {
          showMessage(
            "Please enter your username."
          );

          usernameInput.focus();
          return;
        }

        if (!password) {
          showMessage(
            "Please enter your password."
          );

          passwordInput.focus();
          return;
        }

        setLoading(true);

        try {
          const loginOptions = {
            method: "POST",

            headers: {
              "Content-Type":
                "application/json",
            },

            credentials: "same-origin",

            body: JSON.stringify({
              username,
              password,
            }),
          };
          const response = typeof csrfFetch === "function"
            ? await csrfFetch("/api/auth/login", loginOptions)
            : await fetch("/api/auth/login", loginOptions);

          let result = {};

          try {
            result = await response.json();
          } catch {
            result = {};
          }

          if (!response.ok) {
            const errorMessage = (
              result.message
              || (
                response.status === 403
                  ? "Your account is not active or is waiting for Admin approval."
                  : "Invalid username or password."
              )
            );

            showMessage(errorMessage);
            setLoading(false);
            return;
          }

          if (result.csrfToken && typeof setCsrfToken === "function") {
            setCsrfToken(result.csrfToken);
          }

          showMessage(
            "Sign-in successful. Redirecting...",
            "success"
          );

          window.location.replace("/");
        } catch (error) {
          showMessage(
            "Unable to connect to the server. Please check whether the application server is running."
          );

          setLoading(false);
        }
      }
    );
