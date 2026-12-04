/*
 * Dashboard statistics (FR-12). Every number comes from GET /api/v1/dashboard/stats.
 */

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
