"""scripts/send_requests.py (MON-6): argument checks, sign-in, status counts, and no password in output."""
import io
import importlib.util
import sys
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[2]


def load():
    spec = importlib.util.spec_from_file_location("send_requests", ROOT / "scripts" / "send_requests.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["send_requests"] = module
    spec.loader.exec_module(module)
    return module


send = load()
PASSWORD = "correct-horse-battery-9"


def backend(stats_status: int):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/auth/login":
            ok = request.read().decode().count(PASSWORD) == 1
            return httpx.Response(200 if ok else 401, json={"success": ok})
        if request.url.path == "/api/v1/dashboard/stats":
            return httpx.Response(stats_status, json={"success": stats_status == 200})
        return httpx.Response(404)
    return httpx.MockTransport(handler)


def run(argv, stats_status=200, password=PASSWORD):
    args = send.parse_args(argv)
    out = io.StringIO()
    with httpx.Client(base_url="http://test", transport=backend(stats_status)) as client:
        code = send.run(args, client, ask=lambda _: "analyst1", secret=lambda _: password,
                        wait=lambda _: "", out=out, pace=0, sleep=lambda _: None)
    return code, out.getvalue()


def test_count_and_url_are_checked():
    with pytest.raises(SystemExit):
        send.parse_args(["--count", "0"])
    with pytest.raises(SystemExit):
        send.parse_args(["--count", "501"])
    with pytest.raises(SystemExit):
        send.parse_args(["--url", "ftp://x"])
    assert send.parse_args(["--count", "30"]).url == "http://127.0.0.1:8001"


def test_healthy_backend_reports_200s_and_exits_0():
    code, text = run(["--count", "5"])
    assert code == 0
    assert "Signed in as analyst1." in text and "Sent 5 requests. Status codes: 200: 5" in text


def test_database_down_counts_503s_and_exits_2():
    code, text = run(["--count", "4"], stats_status=503)
    assert code == 2
    assert "503: 4" in text


def test_wrong_password_stops_before_sending_anything():
    code, text = run(["--count", "3"], password="wrong-password-000")
    assert code == 1
    assert "Sign-in failed" in text and "Status codes" not in text


def test_password_never_appears_in_output():
    _, text = run(["--count", "2"])
    assert PASSWORD not in text


def test_script_takes_no_password_argument():
    source = (ROOT / "scripts" / "send_requests.py").read_text(encoding="utf-8")
    assert '"--password"' not in source       # no password option
    assert "os.environ" not in source and "getenv" not in source  # nothing read from the environment
    assert "getpass.getpass" in source
