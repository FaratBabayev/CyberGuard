"""Metric evaluator (MON-3): thresholds, minimum samples, database metrics, alerts on breach and recovery."""
import pytest

from backend.app.db import connect
from backend.app.monitoring.evaluator import BREACH, NO_DATA, OK, Monitor, judge
from backend.app.monitoring.request_metrics import RequestMetrics
from backend.app.monitoring.thresholds import BY_ID
from backend.app.repositories import ai_repo
from backend.tests.ai_fakes import incident_ids
from backend.tests.auth_helpers import signed_in_client
from backend.tests.test_alerts import FakeClock, FakeSender, make_app, upload
from database.init_db import apply_schema

UNREACHABLE = "postgresql://cyberguard:unused@127.0.0.1:1/cyberguard_test"


class RecordingAlerts:
    def __init__(self):
        self.breaches, self.resolved = [], []

    def metric_breach(self, item):
        self.breaches.append(item["id"])

    def metric_resolved(self, item):
        self.resolved.append(item["id"])


@pytest.mark.parametrize("metric_id, value, expected", [
    ("M1", 1500, OK), ("M1", 1500.1, BREACH),          # > 1500 ms
    ("M2", 5, OK), ("M2", 5.1, BREACH),                 # > 5 %
    ("M4", 2, OK), ("M4", 3, BREACH),                   # >= 3 incidents
    ("M5", 8000, OK), ("M5", 8001, BREACH),             # > 8000 ms
    ("M6", 30, OK), ("M6", 31, BREACH),                 # > 30 %
])
def test_each_threshold_just_below_at_and_above(metric_id, value, expected):
    metric = BY_ID[metric_id]
    assert judge(metric, value, metric.min_samples)["status"] == expected


def test_too_few_samples_is_insufficient_data_not_a_breach():
    assert judge(BY_ID["M5"], 99999, 4)["status"] == NO_DATA
    assert judge(BY_ID["M6"], 100.0, 4)["status"] == NO_DATA
    assert judge(BY_ID["M1"], 99999, 19)["status"] == NO_DATA
    assert judge(BY_ID["M1"], 99999, 20)["status"] == BREACH


def test_missing_value_is_no_data():
    assert judge(BY_ID["M2"], None, 0)["status"] == NO_DATA


def test_result_carries_reason_threshold_and_runbook_link():
    item = judge(BY_ID["M6"], 40.0, 10)
    assert item["threshold"] == 30 and item["comparator"] == ">"
    assert item["runbook"] == "RUNBOOK.md#rb-06"
    assert "fallback" in item["reason"].lower() or "answers" in item["reason"]


def monitor_with(requests: RequestMetrics, database_url: str, alerts: RecordingAlerts) -> Monitor:
    return Monitor(requests, database_url, lambda: alerts, clock=FakeClock())


def test_request_metrics_drive_m1_and_m2_and_alerts_once_per_breach():
    requests = RequestMetrics(FakeClock())
    for _ in range(20):
        requests.record("GET", "/api/v1/incidents", 503, 40)
    alerts = RecordingAlerts()
    results = {r["id"]: r for r in monitor_with(requests, UNREACHABLE, alerts).evaluate()}
    assert results["M2"]["status"] == BREACH and results["M2"]["value"] == 100.0
    assert results["M1"]["status"] == OK
    assert alerts.breaches == ["M2"]


def test_recovery_sends_one_resolved_message_and_the_cooldown_limits_repeats():
    clock = FakeClock()
    requests = RequestMetrics(clock)
    alerts = RecordingAlerts()
    monitor = monitor_with(requests, UNREACHABLE, alerts)
    for _ in range(20):
        requests.record("GET", "/api/v1/incidents", 500, 40)
    monitor.evaluate()
    monitor.evaluate()  # still breached: passed on to AlertService, whose cooldown limits repeats
    assert alerts.breaches == ["M2", "M2"] and alerts.resolved == []
    clock.now += 301  # the errors leave the 5-minute window
    for _ in range(20):
        requests.record("GET", "/api/v1/incidents", 200, 40)
    monitor.evaluate()
    monitor.evaluate()
    assert alerts.resolved == ["M2"]  # exactly one [RESOLVED], not one per evaluation


def test_database_down_gives_no_data_for_db_metrics_and_does_not_raise():
    requests = RequestMetrics(FakeClock())
    results = {r["id"]: r for r in monitor_with(requests, UNREACHABLE, RecordingAlerts()).evaluate()}
    for metric_id in ("M4", "M5", "M6"):
        assert results[metric_id]["status"] == NO_DATA
    assert results["M3"]["status"] == "external"  # the health checker decides M3


@pytest.fixture
def db_url(empty_test_schema: str) -> str:
    apply_schema(empty_test_schema)
    return empty_test_schema


def test_m4_counts_critical_incidents_from_the_database(db_url, tmp_path):
    sender = FakeSender()
    app = make_app(db_url, tmp_path, sender)
    client = signed_in_client(app)
    upload(client, "auth_sample.log")  # 2 Critical incidents
    monitor = monitor_with(RequestMetrics(FakeClock()), db_url, RecordingAlerts())
    assert {r["id"]: r for r in monitor.evaluate()}["M4"]["value"] == 2
    upload(client, "auth_sample.log")  # 4 in the last hour
    m4 = {r["id"]: r for r in monitor.evaluate()}["M4"]
    assert (m4["value"], m4["status"]) == (4, BREACH)


def test_m5_and_m6_use_stored_ai_rows(db_url, tmp_path):
    client = signed_in_client(make_app(db_url, tmp_path, FakeSender()))
    incident_id = incident_ids(client, upload(client, "web_access_sample.log")["analysisId"])[0]
    with connect(db_url) as connection:
        for latency in (100, 200, 300, 400, 9000):
            ai_repo.insert_output(connection, incident_id=incident_id, output_type="incident_explanation",
                                  status="success", content="x", model_name="m", latency_ms=latency, attempts=1)
        for _ in range(2):
            ai_repo.insert_output(connection, incident_id=incident_id, output_type="incident_explanation",
                                  status="fallback", content="x", latency_ms=5, attempts=2,
                                  failure_reason="timeout")
        ai_repo.insert_output(connection, incident_id=incident_id, output_type="incident_explanation",
                              status="unavailable", content=None, latency_ms=0, attempts=0,
                              failure_reason="not_configured")  # no Gemini call: not in M5
        connection.commit()
    results = {r["id"]: r for r in monitor_with(RequestMetrics(FakeClock()), db_url, RecordingAlerts()).evaluate()}
    assert results["M5"]["samples"] == 7 and results["M5"]["value"] == 9000  # nearest rank of 7 values
    assert results["M5"]["status"] == BREACH
    # M6 counts every AI row that did not show a Gemini answer: 2 fallbacks + 1 unavailable of 8.
    assert results["M6"]["samples"] == 8
    assert results["M6"]["value"] == 37.5 and results["M6"]["status"] == BREACH
