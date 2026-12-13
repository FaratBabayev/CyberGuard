"""Compute the metrics, compare them with their thresholds and send metric alerts.

    snapshot()        current value and status of all six metrics (used by the dashboard)
    maybe_evaluate()  snapshot + alerts, at most once every 15 s; called after API requests
                      (upload and AI requests force it, so a new Critical incident or fallback
                      is seen at once)

There is no background thread: the work happens after a request, so tests stay deterministic.
An alert is sent when a metric breaches (repeated at most once per 10 minutes while it stays
breached, FR-28a) and one [RESOLVED] message when it is back under the threshold.
With the database down, M4-M6 report "insufficient data" and M1/M2 still work (memory).
"""
import logging
import threading
import time
from typing import Callable, Dict, List, Optional

import psycopg

from backend.app.db import connect
from backend.app.monitoring.request_metrics import RequestMetrics, nearest_rank
from backend.app.monitoring.thresholds import METRICS, Metric
from backend.app.repositories import metrics_repo

logger = logging.getLogger("cyberguard.monitoring")

EVALUATE_EVERY_SECONDS = 15
REQUEST_WINDOW_SECONDS = 5 * 60

OK, BREACH, NO_DATA, EXTERNAL = "ok", "breach", "insufficient_data", "external"


def result(metric: Metric, value: Optional[float], samples: Optional[int], status: str) -> dict:
    return {"id": metric.id, "name": metric.name, "category": metric.category, "unit": metric.unit,
            "value": None if value is None else round(float(value), 1), "samples": samples,
            "comparator": metric.comparator, "threshold": metric.threshold, "window": metric.window,
            "minSamples": metric.min_samples, "status": status, "reason": metric.reason,
            "runbook": metric.runbook_link, "computedBy": metric.computed_by}


def judge(metric: Metric, value: Optional[float], samples: int) -> dict:
    if value is None or samples < metric.min_samples:
        return result(metric, value, samples, NO_DATA)
    return result(metric, value, samples, BREACH if metric.breached(value) else OK)


class Monitor:
    def __init__(self, request_metrics: RequestMetrics, database_url: Optional[str],
                 alerts: Callable[[], object], clock: Callable[[], float] = time.monotonic):
        self.requests = request_metrics
        self.database_url = database_url
        self._alerts = alerts          # returns the current AlertService (tests replace it)
        self._clock = clock
        self._last_run: Optional[float] = None
        self._lock = threading.Lock()
        self.breached: Dict[str, bool] = {}  # metric id -> an alert was raised and not resolved

    # --- values ---

    def _database_metrics(self) -> Dict[str, dict]:
        by_id = {metric.id: metric for metric in METRICS}
        try:
            with connect(self.database_url) as connection:
                critical = metrics_repo.critical_incidents_last_hour(connection)
                latencies = metrics_repo.recent_ai_latencies(connection, 20)
                statuses = metrics_repo.recent_ai_statuses(connection, 10)
        except psycopg.Error as error:
            logger.warning("Database metrics not available (%s)", type(error).__name__)
            return {key: result(by_id[key], None, None, NO_DATA) for key in ("M4", "M5", "M6")}
        fallbacks = sum(status != "success" for status in statuses)
        return {
            "M4": judge(by_id["M4"], critical, 1),
            "M5": judge(by_id["M5"], nearest_rank(latencies, 95), len(latencies)),
            "M6": judge(by_id["M6"], 100.0 * fallbacks / len(statuses) if statuses else None, len(statuses)),
        }

    def snapshot(self) -> List[dict]:
        by_id = {metric.id: metric for metric in METRICS}
        p95, p95_count = self.requests.p95_latency(REQUEST_WINDOW_SECONDS)
        rate, rate_count = self.requests.error_rate(REQUEST_WINDOW_SECONDS)
        values = {
            "M1": judge(by_id["M1"], p95, p95_count),
            "M2": judge(by_id["M2"], rate, rate_count),
            "M3": result(by_id["M3"], None, None, EXTERNAL),
        }
        values.update(self._database_metrics())
        return [values[metric.id] for metric in METRICS]

    # --- alerts ---

    def maybe_evaluate(self, force: bool = False) -> Optional[List[dict]]:
        now = self._clock()
        with self._lock:
            if not force and self._last_run is not None and now - self._last_run < EVALUATE_EVERY_SECONDS:
                return None
            self._last_run = now
        return self.evaluate()

    def evaluate(self) -> List[dict]:
        results = self.snapshot()
        alerts = self._alerts()
        for item in results:
            if item["status"] == BREACH:
                self.breached[item["id"]] = True
                alerts.metric_breach(item)
            elif item["status"] == OK and self.breached.pop(item["id"], False):
                alerts.metric_resolved(item)
        return results
