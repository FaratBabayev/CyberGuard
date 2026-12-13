"""Request metrics (M1 response time, M2 error rate): the rolling window and the middleware."""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app.config import Settings
from backend.app.main import create_app
from backend.app.monitoring.request_metrics import KEEP_SECONDS, RequestMetrics, nearest_rank
from backend.tests.auth_helpers import offline_user

UNUSED_DATABASE_URL = "postgresql://cyberguard:unused@127.0.0.1:1/cyberguard_test"


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def test_nearest_rank_percentile():
    assert nearest_rank([], 95) is None
    assert nearest_rank([7], 95) == 7
    assert nearest_rank(range(1, 101), 95) == 95
    assert nearest_rank(range(1, 21), 95) == 19
    assert nearest_rank([10, 5000, 20, 30], 95) == 5000  # with few samples, the slowest counts


def test_p95_and_error_rate_over_a_window():
    clock = FakeClock()
    metrics = RequestMetrics(clock)
    for number in range(1, 21):
        metrics.record("GET", "/api/v1/incidents", 200, number * 100)
    metrics.record("GET", "/api/v1/incidents", 503, 50)
    p95, count = metrics.p95_latency(300)
    assert (p95, count) == (1900, 21)
    rate, count = metrics.error_rate(300)
    assert count == 21 and rate == pytest.approx(100 / 21)


def test_old_samples_leave_the_window_and_memory():
    clock = FakeClock()
    metrics = RequestMetrics(clock)
    metrics.record("GET", "/api/v1/incidents", 500, 10)
    clock.now += 301
    assert metrics.error_rate(300) == (None, 0)
    assert len(metrics.window(KEEP_SECONDS)) == 1
    clock.now += KEEP_SECONDS
    metrics.record("GET", "/api/v1/incidents", 200, 10)
    assert len(metrics.window(KEEP_SECONDS * 2)) == 1  # the old one was dropped


def test_slow_by_design_routes_are_left_out_of_the_p95():
    metrics = RequestMetrics(FakeClock())
    metrics.record("POST", "/api/v1/analyses", 201, 9000)
    metrics.record("POST", "/api/v1/incidents/{incident_id}/explanation", 200, 15000)
    metrics.record("GET", "/api/v1/analyses", 200, 40)
    assert metrics.p95_latency(300) == (40, 1)
    assert metrics.error_rate(300) == (0.0, 3)  # but every request counts for the error rate


@pytest.fixture
def offline_client(tmp_path: Path) -> TestClient:
    settings = Settings(database_url=UNUSED_DATABASE_URL, test_database_url=UNUSED_DATABASE_URL,
                        log_dir=tmp_path / "logs", upload_dir=tmp_path / "uploads")
    app = create_app(settings)
    offline_user(app, "analyst")
    return TestClient(app)


def test_middleware_records_route_template_and_handled_503(offline_client: TestClient):
    """The database is down: the API answers 503 DATABASE_UNAVAILABLE, and the error rate sees it."""
    response = offline_client.get("/api/v1/incidents/42")
    assert response.status_code == 503
    samples = offline_client.app.state.request_metrics.window(300)
    assert [(s.method, s.route, s.status) for s in samples] == [("GET", "/api/v1/incidents/{incident_id}", 503)]
    assert offline_client.app.state.request_metrics.error_rate(300) == (100.0, 1)


def test_static_files_and_health_are_not_counted(offline_client: TestClient):
    offline_client.get("/")
    offline_client.get("/css/styles.css")
    offline_client.get("/health")
    assert offline_client.app.state.request_metrics.window(300) == []


def test_unknown_api_path_is_recorded_without_the_raw_path(offline_client: TestClient):
    offline_client.get("/api/v1/secret-123")
    sample = offline_client.app.state.request_metrics.window(300)[0]
    assert sample.route == "<no route>" and sample.status == 404


def test_unhandled_exception_counts_as_500(offline_client: TestClient):
    app = offline_client.app

    def boom():
        raise RuntimeError("simulated failure")

    app.add_api_route("/api/v1/test-boom", boom)
    app.router.routes.insert(0, app.router.routes.pop())
    client = TestClient(app, raise_server_exceptions=False)
    assert client.get("/api/v1/test-boom").status_code == 500
    assert [(s.route, s.status) for s in app.state.request_metrics.window(300)] == [("/api/v1/test-boom", 500)]
