/*
 * Log upload (FR-01). The browser checks the extension and size first only to give a
 * quick message; the backend always repeats every check (FR-02a, FR-02b).
 */

const MAX_UPLOAD_BYTES = 5 * 1024 * 1024; // must match the backend limit (D-13)
const ALLOWED_EXTENSIONS = [".log", ".txt"];

function checkFileInBrowser(file) {
  if (!file) return "Choose a file first.";
  const name = file.name.toLowerCase();
  if (!ALLOWED_EXTENSIONS.some((extension) => name.endsWith(extension))) {
    return "Only .log and .txt files are supported.";
  }
  if (file.size === 0) return "The file is empty.";
  if (file.size > MAX_UPLOAD_BYTES) return "The file is larger than 5 MB.";
  return null;
}

function showUploadResult(data) {
  const result = byId("upload-result");
  clear(result);

  const cards = el("div", { className: "cards small" },
    statCard("Total lines", data.totalLines),
    statCard("Parsed events", data.parsedEvents),
    statCard("Skipped lines", data.skippedLines),
    statCard("Suspicious events", data.suspiciousEvents),
    statCard("Incidents", data.incidentCount));
  result.append(cards);

  const severityLine = el("p", {}, "Incidents by severity: ");
  for (const severity of SEVERITIES) {
    severityLine.append(severityBadge(severity), ` ${data.incidentCounts[severity]}  `);
  }
  result.append(severityLine);

  if (data.skippedLines > 0) {
    const shown = data.skippedLineNumbers.join(", ");
    const more = data.skippedLines > data.skippedLineNumbers.length ? " (first 10 shown)" : "";
    result.append(el("p", { className: "muted" },
      `Lines that could not be interpreted: ${shown}${more}.`));
  }

  if (data.criticalIncidentIds && data.criticalIncidentIds.length) {
    const critical = el("p", { className: "critical-note" }, "Critical incidents: ");
    data.criticalIncidentIds.forEach((id, index) => {
      if (index > 0) critical.append(", ");
      critical.append(el("a", { href: `incident.html?id=${id}` }, `#${id}`));
    });
    result.append(critical);
  }

  result.append(el("p", {},
    el("a", { href: `analyses.html?id=${data.analysisId}` }, `View analysis #${data.analysisId}`)));
}

byId("upload-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const message = byId("upload-message");
  const button = byId("upload-button");
  const file = byId("upload-file").files[0];
  clear(byId("upload-result"));

  const problem = checkFileInBrowser(file);
  if (problem) {
    showMessage(message, "error", problem);
    return;
  }

  button.disabled = true;
  showMessage(message, "info", "Uploading and analyzing…");
  try {
    const response = await api.uploadLog(file);
    showMessage(message, "success", response.message);
    showUploadResult(response.data);
    byId("upload-form").reset();
    // Show the new numbers and incidents for this file.
    byId("filter-severity").value = "";
    byId("filter-status").value = "";
    byId("filter-analysis").value = response.data.analysisId;
    loadDashboard();
    loadIncidents(1);
  } catch (error) {
    showError(message, error);
  } finally {
    button.disabled = false;
  }
});
