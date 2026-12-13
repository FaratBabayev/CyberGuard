"""Metric alerts (MON-4): every alert names the metric, value, threshold and runbook section."""
import psycopg
import pytest

from backend.app.alerts.cooldown import COOLDOWN_SECONDS
from backend.app.alerts.rules import AlertService
from backend.app.db import connect
from backend.app.monitoring.thresholds import BY_ID
from database.init_db import apply_schema


class FakeSender:
    def __init__(self):
        self.messages = []

    def send_alert(self, text):
        self.messages.append(text)
        return True


class FakeClock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


def item(metric_id, value, status="breach"):
    m = BY_ID[metric_id]
    return {"id": m.id, "name": m.name, "category": m.category, "unit": m.unit, "value": value,
            "comparator": m.comparator, "threshold": m.threshold, "window": m.window,
            "runbook": m.runbook_link, "status": status}


@pytest.fixture
def db_url(empty_test_schema: str) -> str:
    apply_schema(empty_test_schema)
    return empty_test_schema


def service(sender, clock, database_url=None):
    return AlertService(sender, database_url=database_url, clock=clock, run_in_background=False)


def test_breach_message_has_metric_value_threshold_and_runbook():
    sender, clock = FakeSender(), FakeClock()
    service(sender, clock).metric_breach(item("M2", 62.0))
    assert sender.messages == [
        "[ALERT][SYSTEM] M2 5xx error rate = 62 % (threshold > 5 %, last 5 min, handled 503s included). "
        "Runbook: RUNBOOK.md#rb-02"]


def test_recovery_message_is_resolved_and_names_the_runbook():
    sender, clock = FakeSender(), FakeClock()
    service(sender, clock).metric_resolved(item("M4", 0, status="ok"))
    assert sender.messages[0].startswith("[RESOLVED][BUSINESS] M4 Critical incidents per hour = 0 ")
    assert sender.messages[0].endswith("Runbook: RUNBOOK.md#rb-04")


def test_no_data_is_written_as_no_data_not_zero():
    sender, clock = FakeSender(), FakeClock()
    service(sender, clock).metric_breach(item("M5", None))
    assert "= no data" in sender.messages[0] and "threshold > 8000 ms" in sender.messages[0]


def test_same_metric_alerts_at_most_once_per_cooldown_but_other_metrics_do_not_wait():
    sender, clock = FakeSender(), FakeClock()
    alerts = service(sender, clock)
    alerts.metric_breach(item("M2", 40.0))
    clock.now += COOLDOWN_SECONDS - 1
    alerts.metric_breach(item("M2", 41.0))
    alerts.metric_breach(item("M1", 2000.0))
    assert sender.messages[0].startswith("[ALERT][SYSTEM] M2 ")
    assert sender.messages[1].startswith("[ALERT][SYSTEM] M1 ")
    clock.now += 2
    alerts.metric_breach(item("M2", 42.0))  # after the cooldown it may alert again
    assert len(sender.messages) == 3


def test_failed_delivery_does_not_start_the_cooldown():
    class Down(FakeSender):
        def send_alert(self, text):
            self.messages.append(text)
            return False

    sender, clock = Down(), FakeClock()
    alerts = service(sender, clock)
    alerts.metric_breach(item("M2", 40.0))
    alerts.metric_breach(item("M2", 40.0))  # retried at once because the first was not delivered
    assert len(sender.messages) == 2


def test_metric_alerts_are_recorded_with_their_columns(db_url):
    sender, clock = FakeSender(), FakeClock()
    alerts = service(sender, clock, database_url=db_url)
    alerts.metric_breach(item("M2", 62.0))
    alerts.metric_resolved(item("M2", 0.0, status="ok"))
    with connect(db_url) as connection:
        rows = connection.execute(
            "SELECT alert_type, metric, value, threshold, message FROM sent_alerts ORDER BY id").fetchall()
    assert [row[0] for row in rows] == ["METRIC_BREACH", "METRIC_RESOLVED"]
    assert rows[0][1:4] == ("M2", 62.0, 5.0)
    assert rows[0][4] == sender.messages[0]


def test_database_rejects_an_unknown_alert_type(db_url):
    with connect(db_url) as connection:
        with pytest.raises(psycopg.errors.CheckViolation):
            connection.execute("INSERT INTO sent_alerts (alert_type, alert_key) VALUES ('BOGUS', 'x')")
