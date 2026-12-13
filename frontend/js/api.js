/*
 * The only file that talks to the backend.
 *
 * The frontend is served by the same FastAPI server as the API (decision D-12),
 * so every URL is relative and no CORS setup is needed. No secrets live here.
 *
 * Sign-in (D-16): the session is an HttpOnly cookie that JavaScript cannot read; the browser
 * sends it by itself (same origin). When the server answers 401 UNAUTHENTICATED, the user is
 * sent to the sign-in page and comes back to the same page afterwards.
 *
 * Every API response uses the same envelope:
 *   success: { success: true, message, data, meta? }
 *   error:   { success: false, error: { code, message, details? } }
 */

const API_BASE = "/api/v1";

class ApiError extends Error {
  constructor(message, code, status, details) {
    super(message);
    this.code = code;
    this.status = status;
    this.details = details || [];
  }
}

/** Send a request and return the parsed envelope ({ data, meta, message }). Throws ApiError. */
async function request(path, options) {
  let response;
  try {
    response = await fetch(path, options);
  } catch (networkError) {
    throw new ApiError(
      "Cannot reach the CyberGuard server. Check that the backend is running.",
      "NETWORK_ERROR", 0,
    );
  }

  let body = null;
  try {
    body = await response.json();
  } catch (parseError) {
    // Not JSON (for example a proxy error page). Handled below.
  }

  if (!response.ok || !body || body.success !== true) {
    const error = body && body.error ? body.error : {};
    if (response.status === 401 && error.code === "UNAUTHENTICATED" && !onSignInPage()) {
      goToSignIn();
    }
    throw new ApiError(
      error.message || `The server returned an unexpected response (HTTP ${response.status}).`,
      error.code || "UNEXPECTED_RESPONSE",
      response.status,
      error.details,
    );
  }
  return body;
}

function onSignInPage() {
  return window.location.pathname.endsWith("/login.html");
}

/** Open the sign-in page; after signing in, the user returns to this page. */
function goToSignIn() {
  const here = window.location.pathname.replace(/^\/+/, "") || "index.html";
  window.location.assign(`login.html?next=${encodeURIComponent(here + window.location.search)}`);
}

/** Build a query string, skipping empty values. */
function toQuery(params) {
  const search = new URLSearchParams();
  for (const [name, value] of Object.entries(params || {})) {
    if (value !== null && value !== undefined && value !== "") search.set(name, value);
  }
  const text = search.toString();
  return text ? `?${text}` : "";
}

const api = {
  login(username, password) {
    return request(`${API_BASE}/auth/login`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ username, password }),
    });
  },

  logout() {
    return request(`${API_BASE}/auth/logout`, { method: "POST" });
  },

  me() {
    return request(`${API_BASE}/auth/me`);
  },

  getStats(analysisId) {
    return request(`${API_BASE}/dashboard/stats${toQuery({ analysisId })}`);
  },

  getMonitoring() {
    return request(`${API_BASE}/monitoring/metrics`);
  },

  listIncidents({ severity, status, analysisId, page, limit }) {
    return request(`${API_BASE}/incidents${toQuery({ severity, status, analysisId, page, limit })}`);
  },

  getIncident(id, evidencePage) {
    return request(`${API_BASE}/incidents/${encodeURIComponent(id)}${toQuery({ evidencePage })}`);
  },

  updateIncidentStatus(id, status) {
    return request(`${API_BASE}/incidents/${encodeURIComponent(id)}/status`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ status }),
    });
  },

  listAnalyses(page) {
    return request(`${API_BASE}/analyses${toQuery({ page })}`);
  },

  getAnalysis(id, page) {
    return request(`${API_BASE}/analyses/${encodeURIComponent(id)}${toQuery({ page })}`);
  },

  getExplanation(incidentId) {
    return request(`${API_BASE}/incidents/${encodeURIComponent(incidentId)}/explanation`);
  },

  requestExplanation(incidentId) {
    return request(`${API_BASE}/incidents/${encodeURIComponent(incidentId)}/explanation`, { method: "POST" });
  },

  getSummary(analysisId) {
    return request(`${API_BASE}/analyses/${encodeURIComponent(analysisId)}/summary`);
  },

  requestSummary(analysisId) {
    return request(`${API_BASE}/analyses/${encodeURIComponent(analysisId)}/summary`, { method: "POST" });
  },

  uploadLog(file) {
    const form = new FormData();
    form.append("file", file);
    return request(`${API_BASE}/analyses`, { method: "POST", body: form });
  },
};
