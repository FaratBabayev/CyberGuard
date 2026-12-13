/*
 * Small helpers shared by every page.
 *
 * SECURITY: log content is controlled by whoever wrote the log file, so it must
 * never be treated as HTML. Every helper here builds elements with createElement
 * and sets text with textContent, so no text is ever parsed as HTML.
 */

const INCIDENT_TYPE_LABELS = {
  FAILED_LOGIN_BURST: "Failed login burst",
  LOGIN_SUCCESS_AFTER_FAILURES: "Login success after failures",
  REPEATED_APP_ERROR: "Repeated application error",
  REPEATED_SERVER_ERROR: "Repeated HTTP 5xx errors",
};

const SEVERITIES = ["Low", "Medium", "High", "Critical"];
const STATUSES = ["Open", "Investigating", "Resolved"];

/** Shortcut for document.getElementById. */
function byId(id) {
  return document.getElementById(id);
}

/**
 * Create an element.
 *   el("a", { href: "x.html", className: "link" }, "text or child", otherChild)
 * Strings become text nodes, so they are never parsed as HTML.
 */
function el(tag, attributes, ...children) {
  const element = document.createElement(tag);
  for (const [name, value] of Object.entries(attributes || {})) {
    if (value === null || value === undefined) continue;
    if (name === "className") element.className = value;
    else if (name === "dataset") Object.assign(element.dataset, value);
    else element.setAttribute(name, value);
  }
  for (const child of children) {
    if (child === null || child === undefined) continue;
    element.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return element;
}

/** Remove every child of a node. */
function clear(node) {
  node.replaceChildren();
}

/** Value for display: "—" for null, undefined or empty text. */
function display(value) {
  if (value === null || value === undefined || value === "") return "—";
  return String(value);
}

/** ISO timestamp from the API -> local date and time, or "—". */
function formatDate(iso) {
  if (!iso) return "—";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return display(iso);
  return date.toLocaleString();
}

function formatBytes(bytes) {
  if (bytes === null || bytes === undefined) return "—";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

function incidentTypeLabel(type) {
  return INCIDENT_TYPE_LABELS[type] || display(type);
}

/** Severity badge: color AND text, so it does not rely on color alone. */
function severityBadge(severity) {
  const known = SEVERITIES.includes(severity) ? severity.toLowerCase() : "unknown";
  return el("span", { className: `badge severity-${known}` }, display(severity));
}

function statusBadge(status) {
  const known = STATUSES.includes(status) ? status.toLowerCase() : "unknown";
  return el("span", { className: `badge status-${known}` }, display(status));
}

/** A number card: big value with a label under it. */
function statCard(label, value, extraClass) {
  return el("div", { className: `card ${extraClass || ""}` },
    el("span", { className: "card-value" }, display(value)),
    el("span", { className: "card-label" }, label));
}

const FALLBACK_LABEL = "Fallback (AI unavailable)";

/**
 * Show saved AI text (FR-18, FR-19) as plain text. A badge says where it came from:
 * "AI (Gemini, model)" or "Fallback (AI unavailable)" with the reason in plain words (FR-21).
 */
function showAiText(container, output) {
  clear(container);
  if (!output) return;
  const fallback = output.source === "fallback";
  const meta = el("div", { className: "ai-meta" },
    el("span", { className: `badge ${fallback ? "ai-fallback" : "ai-gemini"}` },
      display(output.label || (fallback ? FALLBACK_LABEL : `AI (Gemini, ${display(output.model)})`))));
  if (fallback && output.reason) meta.append(el("span", { className: "muted small-text" }, output.reason));

  const facts = [`Created ${formatDate(output.createdAt)}`];
  if (output.latencyMs !== null && output.latencyMs !== undefined) {
    facts.push(`waited ${(output.latencyMs / 1000).toFixed(1)} s`);
  }
  if (output.attempts > 1) facts.push(`${output.attempts} Gemini attempts`);
  const note = fallback
    ? "This text was built by fixed rules from the detection facts, not by AI."
    : "AI text can be wrong: check it against the evidence.";

  container.append(
    meta,
    el("div", { className: `ai-text${fallback ? " is-fallback" : ""}` }, output.text),
    el("p", { className: "muted small-text" }, `${facts.join(" · ")}. ${note}`),
  );
}

/**
 * Wire an AI button: load the saved text, and ask for a new one on click.
 * When AI fails, the API still answers with a labelled rule-based text (source "fallback");
 * only this box changes and the rest of the page keeps working (FR-21).
 */
function setUpAiPanel({ button, message, output, load, create, label, retryLabel }) {
  const setLabel = (hasText) => { button.textContent = hasText ? retryLabel : label; };

  load().then((saved) => { showAiText(output, saved); setLabel(Boolean(saved)); })
    .catch((error) => showError(message, error));

  button.addEventListener("click", async () => {
    button.disabled = true;
    showMessage(message, "info", "Asking Gemini… this can take up to 20 seconds.");
    try {
      const saved = await create();
      if (saved && saved.source === "fallback") {
        showMessage(message, "info", "Gemini was not available, so a rule-based text is shown instead.");
      } else {
        clear(message);
      }
      showAiText(output, saved);
      setLabel(true);
    } catch (error) {
      showMessage(message, "error", `AI request failed: ${error.message}`);
    } finally {
      button.disabled = false;
    }
  });
}

/** Show a message box. type: "info", "success" or "error". */
function showMessage(container, type, text, details) {
  clear(container);
  const box = el("div", { className: `message message-${type}`, role: type === "error" ? "alert" : "status" }, text);
  if (details && details.length) {
    const list = el("ul", {});
    for (const item of details) {
      list.append(el("li", {}, item.field ? `${item.field}: ${item.message}` : item.message));
    }
    box.append(list);
  }
  container.append(box);
}

/** Show the error from api.js in a container. */
function showError(container, error) {
  showMessage(container, "error", error.message || "Something went wrong.", error.details);
}

function showLoading(container, text) {
  clear(container);
  container.append(el("p", { className: "muted" }, text || "Loading…"));
}

/** Read one value from the page URL (?id=5 -> "5"). */
function queryParam(name) {
  return new URLSearchParams(window.location.search).get(name);
}

/** Positive whole number from text, or null. */
function positiveInt(text) {
  if (text === null || text === undefined || String(text).trim() === "") return null;
  const number = Number(text);
  return Number.isInteger(number) && number > 0 ? number : null;
}

/**
 * Previous / next buttons for a paginated list.
 * meta: { page, totalPages, total } from the API. onPage(newPage) loads that page.
 */
function renderPagination(container, meta, onPage) {
  clear(container);
  if (!meta || meta.totalPages <= 1) return;

  const previous = el("button", { type: "button", className: "button secondary" }, "Previous");
  previous.disabled = meta.page <= 1;
  previous.addEventListener("click", () => onPage(meta.page - 1));

  const next = el("button", { type: "button", className: "button secondary" }, "Next");
  next.disabled = meta.page >= meta.totalPages;
  next.addEventListener("click", () => onPage(meta.page + 1));

  const info = el("span", { className: "muted" }, `Page ${meta.page} of ${meta.totalPages} (${meta.total} total)`);
  container.append(previous, info, next);
}

/** A table inside a scrollable wrapper. headers: ["ID", ...]. rows: array of arrays of cells. */
function buildTable(headers, rows, caption) {
  const table = el("table", {});
  if (caption) table.append(el("caption", { className: "visually-hidden" }, caption));
  const headRow = el("tr", {});
  for (const header of headers) headRow.append(el("th", { scope: "col" }, header));
  table.append(el("thead", {}, headRow));

  const body = el("tbody", {});
  for (const cells of rows) {
    const row = el("tr", {});
    for (const cell of cells) row.append(el("td", {}, cell));
    body.append(row);
  }
  table.append(body);
  return el("div", { className: "table-wrap" }, table);
}
