/*
 * Analysis history (FR-17).
 *   analyses.html       -> list of every analysis, newest first
 *   analyses.html?id=N  -> one analysis with its incidents
 */

const analysisId = positiveInt(queryParam("id"));

function severitySummary(counts) {
  const wrapper = el("span", { className: "badges" });
  for (const severity of SEVERITIES) {
    if (counts[severity] > 0) wrapper.append(severityBadge(severity), ` ${counts[severity]} `);
  }
  if (!wrapper.childNodes.length) wrapper.append("None");
  return wrapper;
}

function analysisRow(analysis) {
  return [
    String(analysis.id),
    el("a", { href: `analyses.html?id=${analysis.id}` }, display(analysis.originalFilename)),
    formatDate(analysis.createdAt),
    String(analysis.parsedEvents),
    String(analysis.skippedLines),
    String(analysis.suspiciousEvents),
    severitySummary(analysis.incidentCounts),
  ];
}

async function loadHistory(page) {
  const message = byId("analyses-message");
  const list = byId("history-list");
  byId("history-section").hidden = false;
  showLoading(message, "Loading analyses…");

  let result;
  try {
    result = await api.listAnalyses(page);
  } catch (error) {
    showError(message, error);
    return;
  }
  clear(message);
  clear(list);
  if (!result.data.length) {
    list.append(el("p", { className: "muted" }, "No analyses yet. Upload a log file on the dashboard."));
  } else {
    list.append(buildTable(
      ["ID", "File", "Uploaded", "Parsed events", "Skipped lines", "Suspicious", "Incidents"],
      result.data.map(analysisRow),
      "Analyses",
    ));
  }
  renderPagination(byId("history-pagination"), result.meta, loadHistory);
}

function showAnalysis(analysis) {
  document.title = `CyberGuard — Analysis #${analysis.id}`;
  byId("analysis-title").textContent = `Analysis #${analysis.id}: ${display(analysis.originalFilename)}`;

  const fields = byId("analysis-fields");
  clear(fields);
  const rows = [
    ["Uploaded", formatDate(analysis.createdAt)],
    ["File size", formatBytes(analysis.sizeBytes)],
    ["Status", display(analysis.status)],
  ];
  for (const [label, value] of rows) fields.append(el("dt", {}, label), el("dd", {}, value));

  const cards = byId("analysis-cards");
  clear(cards);
  cards.append(
    statCard("Total lines", analysis.totalLines),
    statCard("Parsed events", analysis.parsedEvents),
    statCard("Skipped lines", analysis.skippedLines),
    statCard("Suspicious events", analysis.suspiciousEvents),
    statCard("Incidents", analysis.incidentCount),
  );
}

function analysisIncidentRow(incident) {
  return [
    String(incident.id),
    severityBadge(incident.severity),
    incidentTypeLabel(incident.incidentType),
    el("a", { href: `incident.html?id=${incident.id}` }, display(incident.title)),
    statusBadge(incident.status),
    String(incident.peakCount),
  ];
}

async function loadAnalysis(page) {
  const message = byId("analyses-message");
  showLoading(message, "Loading analysis…");

  let data;
  try {
    data = (await api.getAnalysis(analysisId, page)).data;
  } catch (error) {
    showError(message, error);
    return;
  }
  clear(message);
  showAnalysis(data.analysis);

  const list = byId("analysis-incidents");
  clear(list);
  if (!data.incidents.length) {
    list.append(el("p", { className: "muted" }, "No incidents were detected in this file."));
  } else {
    list.append(buildTable(
      ["ID", "Severity", "Type", "Title", "Status", "Peak count"],
      data.incidents.map(analysisIncidentRow),
      "Incidents in this analysis",
    ));
  }
  renderPagination(byId("analysis-pagination"), data.incidentPagination, loadAnalysis);
  byId("analysis-section").hidden = false;
  if (!summaryReady) setUpSummary();
}

let summaryReady = false; // the summary panel is set up once, not on every incident page

function setUpSummary() {
  summaryReady = true;
  setUpAiPanel({
    button: byId("summary-button"),
    message: byId("summary-message"),
    output: byId("summary-output"),
    load: async () => (await api.getSummary(analysisId)).data.summary,
    create: async () => (await api.requestSummary(analysisId)).data.summary,
    label: "Summarize with AI",
    retryLabel: "Summarize again",
  });
}

if (queryParam("id") !== null && !analysisId) {
  showMessage(byId("analyses-message"), "error", "The analysis ID in the address is not valid.");
} else if (analysisId) {
  loadAnalysis(1);
} else {
  loadHistory(1);
}
