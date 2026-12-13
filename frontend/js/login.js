/*
 * Sign-in page (D-16). The password goes only to POST /api/v1/auth/login; the answer sets an
 * HttpOnly cookie that this script cannot read. Nothing is kept in browser storage.
 */

/**
 * Where to go after signing in. Only a page of this site is allowed (for example
 * "incident.html?id=4"), never a full URL, "//host" or "javascript:", so the link cannot
 * send the user to another website (open redirect).
 */
const SAFE_NEXT_PAGE = /^[a-z0-9-]+\.html(\?[A-Za-z0-9=&%._-]*)?$/;

function nextPage() {
  const next = queryParam("next");
  return next && SAFE_NEXT_PAGE.test(next) ? next : "index.html";
}

async function redirectIfSignedIn() {
  try {
    await api.me();
    window.location.replace(nextPage());
  } catch (error) {
    // Not signed in: stay on this page.
  }
}

byId("login-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const message = byId("login-message");
  const button = byId("login-button");
  const username = byId("login-username").value.trim();
  const password = byId("login-password").value;
  if (!username || !password) {
    showMessage(message, "error", "Enter your username and password.");
    return;
  }

  button.disabled = true;
  showMessage(message, "info", "Signing in…");
  try {
    await api.login(username, password);
    window.location.replace(nextPage());
  } catch (error) {
    byId("login-password").value = "";
    showError(message, error);
    byId("login-password").focus();
  } finally {
    button.disabled = false;
  }
});

redirectIfSignedIn();
