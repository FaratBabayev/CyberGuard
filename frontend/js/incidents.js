/*
 * Incident list with severity, status and analysis filters (FR-10, FR-13).
 * Filters are kept in the page URL (?severity=High&status=Open&analysisId=3),
 * so a filtered list can be bookmarked or linked from other pages.
 */

const incidentState = { page: 1 };

function readFiltersFromUrl() {
  const severity = queryParam("severity");
  const status = queryParam("status");
  byId("filter-severity").value = SEVERITIES.includes(severity) ? severity : "";
  byId("filter-status").value = STATUSES.includes(status) ? status : "";
  const analysisId = positiveInt(queryParam("analysisId"));
  byId("filter-analysis").value = analysisId || "";
}

function currentFilters() {
  return {
    severity: byId("filter-severity").value,
    status: byId("filter-status").value,
    analysisId: positiveInt(byId("filter-analysis").value),
  };
}

function writeFiltersToUrl(filters) {
  const search = new URLSearchParams();
  for (const [name, value] of Object.entries(filters)) {
    if (value) search.set(name, value);
  }
  const text = search.toString();
  window.history.replaceState(null, "", text ? `?${text}` : window.location.pathname);
}

function incidentRow(incident) {
  return [
    String(incident.id),
    severityBadge(incident.severity),
    incidentTypeLabel(incident.incidentType),
    el("a", { href: `incident.html?id=${incident.id}` }, display(incident.title)),
    statusBadge(incident.status),
    String(incident.peakCount),
    el("a", { href: `analyses.html?id=${incident.analysisId}` }, `#${incident.analysisId}`),
    formatDate(incident.createdAt),
  ];
}

async function loadIncidents(page) {
  incidentState.page = page || 1;
  const message = byId("incidents-message");
  const list = byId("incidents-list");
  const pagination = byId("incidents-pagination");
  const filters = currentFilters();

  if (byId("filter-analysis").value && !filters.analysisId) {
    showMessage(message, "error", "Analysis ID must be a whole number greater than 0.");
    return;
  }
  writeFiltersToUrl(filters);
  showLoading(message, "Loading incidents…");

  let result;
  try {
    result = await api.listIncidents({ ...filters, page: incidentState.page });
  } catch (error) {
    clear(list);
    clear(pagination);
    showError(message, error);
    return;
  }
  clear(message);
  clear(list);

  if (!result.data.length) {
    const anyFilter = filters.severity || filters.status || filters.analysisId;
    list.append(el("p", { className: "muted" },
      anyFilter ? "No incidents match these filters." : "No incidents yet."));
  } else {
    list.append(buildTable(
      ["ID", "Severity", "Type", "Title", "Status", "Peak count", "Analysis", "Detected"],
      result.data.map(incidentRow),
      "Incidents",
    ));
  }
  renderPagination(pagination, result.meta, loadIncidents);
}

byId("incident-filters").addEventListener("submit", (event) => {
  event.preventDefault();
  loadIncidents(1);
});

byId("filter-reset").addEventListener("click", () => {
  byId("filter-severity").value = "";
  byId("filter-status").value = "";
  byId("filter-analysis").value = "";
  loadIncidents(1);
});

readFiltersFromUrl();
loadIncidents(1);
