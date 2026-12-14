/*
 * Incident details, evidence and status change (FR-10, FR-11).
 * Page URL: incident.html?id=N
 */

const incidentId = positiveInt(queryParam("id"));
let loadedIncident = null; // last incident shown, kept so a status change can update it

function addField(list, label, value) {
  list.append(el("dt", {}, label), el("dd", {}, value instanceof Node ? value : display(value)));
}

function windowText(incident) {
  return `${formatDate(incident.windowStart)} → ${formatDate(incident.windowEnd)}`;
}

function showIncident(incident) {
  document.title = `CyberGuard — Incident #${incident.id}`;
  byId("incident-title").textContent = `#${incident.id} ${display(incident.title)}`;

  const badges = byId("incident-badges");
  clear(badges);
  badges.append(severityBadge(incident.severity), statusBadge(incident.status));

  const fields = byId("incident-fields");
  clear(fields);
  addField(fields, "Type", incidentTypeLabel(incident.incidentType));
  addField(fields, "Analysis", el("a", { href: `analyses.html?id=${incident.analysisId}` }, `#${incident.analysisId}`));
  if (incident.sourceIp) addField(fields, "Source IP", incident.sourceIp);
  if (incident.endpoint) addField(fields, "Endpoint", incident.endpoint);
  if (incident.component) addField(fields, "Component", incident.component);
  if (incident.normalizedMessage) addField(fields, "Error message", incident.normalizedMessage);
  addField(fields, "Peak count", incident.peakCount);
  addField(fields, "Evidence count", incident.evidenceCount);
  addField(fields, "Time window", windowText(incident));
  if (incident.summary && incident.summary.windowSeconds) {
    addField(fields, "Rule", `${display(incident.summary.rule)} (window ${incident.summary.windowSeconds / 60} min)`);
  }
  addField(fields, "Detected", formatDate(incident.createdAt));
  addField(fields, "Last status change", formatDate(incident.updatedAt));
  if (incident.statusChangedBy) addField(fields, "Status changed by", incident.statusChangedBy);

  byId("status-select").value = incident.status;
  byId("incident-section").hidden = false;
}

function evidenceRow(event) {
  let request = "";
  if (event.endpoint) {
    request = `${event.httpMethod || ""} ${event.endpoint}`.trim();
    if (event.httpStatus) request += ` → ${event.httpStatus}`;
  }
  return [
    display(event.lineNumber),
    formatDate(event.occurredAt),
    display(event.eventType),
    display(event.outcome),
    display(event.username),
    display(event.sourceIp),
    display(request),
    display(event.component),
    el("span", { className: "log-text" }, display(event.message)),
  ];
}

function showEvidence(incident) {
  const list = byId("evidence-list");
  clear(list);
  if (!incident.evidence.length) {
    list.append(el("p", { className: "muted" }, "No evidence events."));
  } else {
    list.append(buildTable(
      ["Line", "Time", "Event", "Outcome", "Username", "Source IP", "Request", "Component", "Message"],
      incident.evidence.map(evidenceRow),
      "Evidence events",
    ));
  }
  renderPagination(byId("evidence-pagination"), incident.evidencePagination, loadIncident);
  byId("evidence-section").hidden = false;
}

async function loadIncident(evidencePage) {
  const message = byId("incident-message");
  if (!incidentId) {
    showMessage(message, "error", "No valid incident ID in the address. Open an incident from the dashboard.");
    return;
  }
  showLoading(message, "Loading incident…");
  try {
    const incident = (await api.getIncident(incidentId, evidencePage)).data;
    loadedIncident = incident;
    clear(message);
    showIncident(incident);
    showEvidence(incident);
  } catch (error) {
    showError(message, error);
  }
}

byId("status-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const message = byId("status-message");
  const button = byId("status-button");
  button.disabled = true;
  showMessage(message, "info", "Saving…");
  try {
    const response = await api.updateIncidentStatus(incidentId, byId("status-select").value);
    showMessage(message, "success", response.message);
    // Keep everything already shown; only the status, its time and who changed it.
    loadedIncident = {
      ...loadedIncident,
      status: response.data.status,
      updatedAt: response.data.updatedAt,
      statusChangedBy: response.data.statusChangedBy,
    };
    showIncident(loadedIncident);
  } catch (error) {
    showError(message, error);
  } finally {
    button.disabled = false;
  }
});

function setUpExplanation() {
  setUpAiPanel({
    button: byId("ai-explain-button"),
    message: byId("ai-message"),
    output: byId("ai-output"),
    load: async () => (await api.getExplanation(incidentId)).data.explanation,
    create: async () => (await api.requestExplanation(incidentId)).data.explanation,
    label: "Explain with AI",
    retryLabel: "Explain again",
  });
  byId("ai-section").hidden = false;
}

loadIncident(1).then(() => {
  if (loadedIncident) setUpExplanation();
});
