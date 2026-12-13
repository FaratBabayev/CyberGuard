/*
 * Signed-in user in the page header (D-16): name, role and a Sign out button.
 *
 * The role is written to <body data-role="...">. CSS then hides controls a viewer cannot use
 * (elements with class "analyst-only") and shows the read-only notice. This only improves the
 * experience: the server checks the role on every request and answers 403 to a viewer.
 */

async function loadSession() {
  let user;
  try {
    user = (await api.me()).data;
  } catch (error) {
    return null; // 401 already sends the user to the sign-in page (api.js)
  }
  document.body.dataset.role = user.role;
  byId("user-name").textContent = user.username;
  const role = byId("user-role");
  role.textContent = user.role;
  role.className = `badge role-${user.role === "analyst" ? "analyst" : "viewer"}`;
  byId("user-chip").hidden = false;
  return user;
}

byId("sign-out").addEventListener("click", async () => {
  try {
    await api.logout();
  } finally {
    window.location.assign("login.html");
  }
});

const sessionReady = loadSession();
