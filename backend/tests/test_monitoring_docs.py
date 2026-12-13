"""The runbook and the monitoring docs match the code (MON-7, MON-8): every alert has a section,
and every anchor the code names exists. This stops the docs from drifting."""
import re
from pathlib import Path

from backend.app.monitoring.thresholds import ALL_RUNBOOK_ANCHORS, METRICS

ROOT = Path(__file__).resolve().parents[2]
RUNBOOK = (ROOT / "RUNBOOK.md").read_text(encoding="utf-8")
MONITORING = (ROOT / "MONITORING.md").read_text(encoding="utf-8")


def anchors_in_runbook() -> set:
    return set(re.findall(r'<a id="(rb-\d\d)"></a>', RUNBOOK))


def test_runbook_has_a_section_for_every_alert():
    assert anchors_in_runbook() == {f"rb-{n:02d}" for n in range(1, 10)}
    assert set(ALL_RUNBOOK_ANCHORS) == anchors_in_runbook()


def test_code_names_only_anchors_that_exist():
    code = [ROOT / "backend" / "app" / "monitoring" / "thresholds.py",
            ROOT / "backend" / "app" / "alerts" / "rules.py",
            ROOT / "monitoring" / "health_checker.py"]
    named = set()
    for path in code:
        named |= set(re.findall(r"RUNBOOK\.md#(rb-\d\d)", path.read_text(encoding="utf-8")))
        named |= set(re.findall(r"\"(rb-\d\d)\"", path.read_text(encoding="utf-8")))
    assert named <= anchors_in_runbook()


def test_every_metric_is_documented_with_its_runbook_and_live_or_test_status():
    for metric in METRICS:
        assert f"| {metric.id} " in MONITORING, metric.id
        assert metric.runbook_link in MONITORING, metric.id
    assert MONITORING.count("tests only") >= 2  # M1 and M5 are honest about it


def test_runbook_states_the_live_triggers_for_the_demo():
    for trigger in ("auth_sample.log", "GEMINI_MODEL", "send_requests.py", "Stop-Service"):
        assert trigger in RUNBOOK
