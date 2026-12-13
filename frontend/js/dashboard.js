/*
 * Dashboard statistics (FR-12). Every number comes from GET /api/v1/dashboard/stats.
 */

/**
 * Horizontal bars, one per severity, scaled to the largest count (FR-12 design polish).
 * Widths are set with the DOM style property (allowed by the strict CSP); no inline style attributes.
 */
function renderSeverityChart(container, counts) {
  if (!container) return;
  clear(container);
  const total = SEVERITIES.reduce((sum, severity) => sum + (counts[severity] || 0), 0);
  if (!total) {
    container.append(el("p", { className: "muted" }, "No incidents yet, so there is nothing to chart."));
    return;
  }
  const largest = Math.max(...SEVERITIES.map((severity) => counts[severity] || 0));
  for (const severity of SEVERITIES) {
    const count = counts[severity] || 0;
    const fill = el("span", { className: `bar-fill severity-${severity.toLowerCase()}` });
    fill.style.width = `${Math.round((count / largest) * 100)}%`;
    container.append(el("div", { className: "bar-row" },
      el("span", { className: "bar-label" }, severity),
      el("span", { className: "bar-track", role: "presentation" }, fill),
      el("span", { className: "bar-count" }, String(count))));
  }
}

async function loadDashboard() {
  const message = byId("stats-message");
  const cards = byId("stats-cards");
  const statusCards = byId("status-cards");
  const recent = byId("recent-analyses");
  showLoading(message, "Loading statistics…");

  let stats;
  try {
    stats = (await api.getStats()).data;
  } catch (error) {
    showError(message, error);
    return;
  }
  clear(message);

  clear(cards);
  cards.append(
    statCard("Parsed events", stats.totalParsedEvents),
    statCard("Suspicious events", stats.suspiciousEvents),
  );
  for (const severity of SEVERITIES) {
    cards.append(statCard(`${severity} incidents`, stats.incidentsBySeverity[severity],
      `severity-card severity-${severity.toLowerCase()}`));
  }

  clear(statusCards);
  for (const status of STATUSES) {
    statusCards.append(statCard(status, stats.incidentsByStatus[status]));
  }
  renderSeverityChart(byId("severity-chart"), stats.incidentsBySeverity);

  clear(recent);
  if (!stats.recentAnalyses.length) {
    recent.append(el("p", { className: "muted" }, "No analyses yet. Upload a log file to start."));
    return;
  }
  const list = el("ul", { className: "plain-list" });
  for (const analysis of stats.recentAnalyses) {
    list.append(el("li", {},
      el("a", { href: `analyses.html?id=${analysis.id}` }, `#${analysis.id} ${analysis.originalFilename}`),
      el("span", { className: "muted" },
        ` — ${analysis.parsedEvents} events, ${analysis.incidentCount} ${analysis.incidentCount === 1 ? "incident" : "incidents"}, ${formatDate(analysis.createdAt)}`)));
  }
  recent.append(list);
}

loadDashboard();
