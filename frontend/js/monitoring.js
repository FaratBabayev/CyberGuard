/*
 * System health panel (MON-5). Every value comes from GET /api/v1/monitoring/metrics.
 * Built with DOM methods only: the alert texts come from the server.
 */

const STATUS_LABELS = {
  ok: "OK",
  breach: "Over threshold",
  insufficient_data: "Not enough data",
  external: "Checked by health checker",
};

function metricValueText(item) {
  if (item.value === null || item.value === undefined) return "no data";
  const unit = item.unit ? ` ${item.unit}` : "";
  return `${item.value}${unit}`;
}

function metricCard(item) {
  const unit = item.unit ? ` ${item.unit}` : "";
  return el("article", { className: `metric-card metric-${item.status}` },
    el("p", { className: "metric-head" },
      el("span", { className: "badge" }, item.id),
      el("span", { className: "muted small-text" }, item.category.toLowerCase())),
    el("h3", { className: "metric-name" }, item.name),
    el("p", { className: "metric-value" }, metricValueText(item)),
    el("p", { className: "small-text" },
      `Threshold ${item.comparator} ${item.threshold}${unit} · ${item.window}`),
    el("p", { className: "muted small-text" }, item.reason),
    el("p", { className: "metric-status small-text" },
      el("strong", {}, STATUS_LABELS[item.status] || item.status), " · ",
      el("a", { href: `RUNBOOK.md#${item.runbook.split("#")[1]}` }, "Runbook")),
  );
}

function renderAlerts(container, alerts) {
  clear(container);
  if (!alerts.length) {
    container.append(el("p", { className: "muted" }, "No alerts have been sent yet."));
    return;
  }
  const list = el("ul", { className: "alert-list" });
  for (const alert of alerts) {
    list.append(el("li", {},
      el("time", { dateTime: alert.sentAt }, formatDate(alert.sentAt)), " ",
      el("span", { className: "small-text" }, display(alert.message || alert.type))));
  }
  container.append(list);
}

async function loadMonitoring() {
  const message = byId("monitoring-message");
  const cards = byId("monitoring-cards");
  const alerts = byId("monitoring-alerts");
  if (!cards) return;
  showLoading(message, "Checking the system…");
  let data;
  try {
    data = (await api.getMonitoring()).data;
  } catch (error) {
    showError(message, error);
    return;
  }
  clear(message);
  clear(cards);
  for (const item of data.metrics) cards.append(metricCard(item));
  renderAlerts(alerts, data.recentAlerts);
}

loadMonitoring();
setInterval(loadMonitoring, 10000);
