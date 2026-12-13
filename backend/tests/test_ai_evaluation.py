"""scripts/evaluate_ai.py and the evaluation set (AI-6). Offline: the seeded fake client only."""
import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
TEST_SET = ROOT / "evaluation" / "ai_test_set.json"


def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def evaluate():
    return load("evaluate_ai", ROOT / "scripts" / "evaluate_ai.py")


def test_committed_test_set_matches_the_builder():
    """Rebuilding the set from the samples gives the committed file (nothing edited by hand)."""
    builder = load("build_cases", ROOT / "evaluation" / "build_cases.py")
    committed = json.loads(TEST_SET.read_text(encoding="utf-8"))
    rebuilt = json.loads(json.dumps(builder.build_test_set(), sort_keys=True))
    assert committed == rebuilt


def test_test_set_has_the_agreed_cases():
    cases = json.loads(TEST_SET.read_text(encoding="utf-8"))["cases"]
    ids = {case["id"] for case in cases}
    assert len(cases) == 32
    assert "edge-prompt-injection" in ids and "summary-more-than-ten" in ids
    assert sum(case["kind"] == "summary" for case in cases) == 8
    assert {case["source"] for case in cases} >= {"auth_sample.log", "xss_test.log", "synthetic"}
    # Only sanitized data: no full IP address in any payload.
    assert "203.0.113.77" not in TEST_SET.read_text(encoding="utf-8")


def test_fake_run_reports_every_metric_and_catches_the_bad_answers(evaluate, tmp_path):
    report, out = tmp_path / "AI_EVALUATION.md", tmp_path / "results"
    assert evaluate.main(["--client", "fake", "--report", str(report), "--out", str(out)]) == 0

    raw = json.loads(next(out.glob("*-fake.json")).read_text(encoding="utf-8"))
    metrics = raw["metrics"]
    for key in ("firstAttemptCompliance", "retryRate", "fallbackRate", "errorRate", "errorsByReason",
                "finalCompliance", "privacyLeaks", "summaryCountAccuracy", "p50LatencyMs", "p95LatencyMs",
                "maxLatencyMs", "ruleViolations"):
        assert key in metrics, key
    assert metrics["privacyLeaks"] == 0
    assert metrics["finalCompliance"] == 100.0
    assert metrics["summaryCountAccuracy"] == 100.0
    assert metrics["firstAttemptCompliance"] < 100.0  # the fake's bad answers were really caught
    assert metrics["fallbackRate"] > 0 and metrics["retryRate"] > 0
    assert metrics["promptInjection"]["source"] == "fallback"
    assert metrics["promptInjection"]["leakShown"] is False

    text = report.read_text(encoding="utf-8")
    assert "Offline run with the seeded fake client" in text
    assert "Real Gemini run — to be filled in by the team" in text  # placeholder kept


def test_fake_run_is_deterministic(evaluate):
    cases = json.loads(TEST_SET.read_text(encoding="utf-8"))["cases"]
    first = evaluate.summarize(evaluate.run(cases, evaluate.SeededFakeGemini(7)))
    second = evaluate.summarize(evaluate.run(cases, evaluate.SeededFakeGemini(7)))
    for key in ("firstAttemptCompliance", "fallbackRate", "ruleViolations"):
        assert first[key] == second[key]


def test_report_section_is_replaced_not_appended(evaluate, tmp_path):
    report = tmp_path / "r.md"
    evaluate.write_report(report, "fake", "SECTION-ONE\n")
    evaluate.write_report(report, "fake", "SECTION-TWO\n")
    text = report.read_text(encoding="utf-8")
    assert "SECTION-TWO" in text and "SECTION-ONE" not in text and text.count("results:fake:start") == 1


def test_gemini_mode_without_a_key_stops_with_a_clear_error(evaluate, monkeypatch, capsys):
    from backend.app import config
    monkeypatch.setattr(config, "load_settings",
                        lambda: config.Settings(database_url="postgresql://u@h/db_test"))
    assert evaluate.main(["--client", "gemini"]) == 1
    assert "GEMINI_API_KEY" in capsys.readouterr().err


def test_percentile_nearest_rank(evaluate):
    assert evaluate.percentile([], 95) is None
    assert evaluate.percentile([5], 95) == 5
    assert evaluate.percentile(list(range(1, 21)), 95) == 19
    assert evaluate.percentile(list(range(1, 21)), 50) == 10
