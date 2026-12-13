"""The six monitored metrics (MONITORING.md): what is measured, the threshold, and why.

Every alert names its runbook section (RUNBOOK.md). M3 is evaluated by the separate health
checker (monitoring/health_checker.py), because a server cannot report that it is down; it is
listed here so the dashboard and the docs show all six in one place.

The existing event alerts keep their own runbook sections:
    RB-07 FR-22 Critical incident   RB-08 FR-26 burst of unhandled 500s   RB-09 FR-27 AI failures in a row
"""
from dataclasses import dataclass
from typing import Dict, Optional, Tuple

RUNBOOK = "RUNBOOK.md"


@dataclass(frozen=True)
class Metric:
    id: str
    name: str
    category: str          # SYSTEM, BUSINESS or AI
    unit: str              # "ms", "%" or "" (a count)
    comparator: str        # ">" or ">=": the value breaches when value <comparator> threshold
    threshold: float
    window: str            # in plain words, shown in alerts and on the dashboard
    min_samples: int       # fewer samples than this: "insufficient data", no alert
    reason: str            # one sentence: why this threshold
    runbook: str           # anchor in RUNBOOK.md
    computed_by: str       # where the value comes from

    def breached(self, value: float) -> bool:
        return value > self.threshold if self.comparator == ">" else value >= self.threshold

    @property
    def runbook_link(self) -> str:
        return f"{RUNBOOK}#{self.runbook}"

    def threshold_text(self) -> str:
        return f"{self.comparator} {format_value(self.threshold, self.unit)}"


def format_value(value: Optional[float], unit: str) -> str:
    if value is None:
        return "no data"
    number = f"{value:.0f}" if unit in ("ms", "") or float(value).is_integer() else f"{value:.1f}"
    return f"{number} {unit}".strip() if unit else number


METRICS: Tuple[Metric, ...] = (
    Metric("M1", "API p95 response time", "SYSTEM", "ms", ">", 1500,
           "last 5 min, upload and AI requests excluded", 20,
           "The dashboard makes 3-4 API calls per page, so a p95 above 1.5 s makes pages feel broken "
           "to an analyst under pressure.",
           "rb-01", "backend, in memory"),
    Metric("M2", "5xx error rate", "SYSTEM", "%", ">", 5,
           "last 5 min, handled 503s included", 20,
           "More than 1 failed request in 20 means users regularly see errors, which a local "
           "single-team tool should never do.",
           "rb-02", "backend, in memory"),
    Metric("M3", "Failed health checks in a row", "SYSTEM", "", ">=", 3,
           "one check every 60 s", 1,
           "Three minutes of failures ignores a single network blip but still alerts before an analyst "
           "notices.",
           "rb-03", "health checker (separate process)"),
    Metric("M4", "Critical incidents per hour", "BUSINESS", "", ">=", 3,
           "last 60 min", 0,
           "Each Critical incident is already alerted on its own; three in one hour suggests a "
           "coordinated attack that needs escalation, not one-by-one triage.",
           "rb-04", "database"),
    Metric("M5", "AI p95 response time", "AI", "ms", ">", 8000,
           "last 20 AI requests that called Gemini, past 24 h", 5,
           "The UI promises an answer within 20 s; a p95 over 8 s means users wait too long and we are "
           "close to timeouts that force fallbacks.",
           "rb-05", "database"),
    Metric("M6", "AI fallback rate", "AI", "%", ">", 30,
           "last 10 AI requests, past 24 h", 5,
           "If almost one in three answers is the template, the AI feature is effectively down and the "
           "key, model, quota or prompt must be checked.",
           "rb-06", "database"),
)

BY_ID: Dict[str, Metric] = {metric.id: metric for metric in METRICS}

# Runbook sections of the event alerts (not threshold metrics of this table).
EVENT_RUNBOOKS = {"CRITICAL_INCIDENT": "rb-07", "HTTP_500_BURST": "rb-08", "AI_FAILURES": "rb-09"}
ALL_RUNBOOK_ANCHORS = tuple(m.runbook for m in METRICS) + tuple(EVENT_RUNBOOKS.values())
