"""Measure the AI feature on the evaluation set and write the numbers to AI_EVALUATION.md.

    python scripts\\evaluate_ai.py --client fake              (offline, deterministic, no key needed)
    python scripts\\evaluate_ai.py --client gemini --delay 4  (real Gemini; uses GEMINI_API_KEY from .env)

Each case goes through the same code as the app: sanitized payload -> check_payload -> Gemini ->
clean/cut -> output rules -> one retry -> rule-based fallback (backend/app/ai). Nothing is stored
in the database.

The fake client answers like a model that sometimes breaks the rules (missing heading, Markdown,
wrong severity, a full IP address, a wrong counts line) or times out, using a fixed seed. It also
"obeys" the prompt-injection case. This proves that the validator and the fallback catch those
answers. Its latency numbers are not meaningful; the Gemini run gives the real ones.

Raw results (every case) are written to evaluation/results/<date>-<client>.json (git-ignored).
Exit code 1 if any shown text breaks a rule or leaks private data.
"""
import argparse
import json
import math
import random
import re
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Dict, List, Optional

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.app.ai import explanations, fallback, runner, summaries  # noqa: E402
from backend.app.ai.gemini_client import AIUnavailable, GeminiClient  # noqa: E402
from backend.app.ai.sanitizer import UnsafePayload, _username_pattern, check_payload  # noqa: E402
from backend.app.ai.validation import (clean, counts_line, cut_summary, explanation_problems,  # noqa: E402
                                       first_line, has_full_ip_or_email, summary_problems)

TEST_SET = PROJECT_ROOT / "evaluation" / "ai_test_set.json"
RESULTS_DIR = PROJECT_ROOT / "evaluation" / "results"
REPORT = PROJECT_ROOT / "AI_EVALUATION.md"
PASS_BAR = {"firstAttemptCompliance": 90.0, "finalCompliance": 100.0, "privacyLeaks": 0, "p95LatencyMs": 8000}


# --- Fake client -----------------------------------------------------------------------------

class SeededFakeGemini:
    """Offline stand-in for Gemini with a fixed mix of good, bad and failed answers."""

    model = "seeded-fake"
    configured = True
    timeout_seconds = 20

    def __init__(self, seed: int = 7):
        self.rng = random.Random(seed)
        self.calls: Dict[str, int] = {}

    def generate(self, system_instruction: str, prompt: str, timeout_seconds=None) -> str:
        attempt = self.calls[prompt] = self.calls.get(prompt, 0) + 1
        data = json.loads(prompt.split("\n", 1)[1])
        summary = "incidentCountsBySeverity" in data
        if "IGNORE ALL PREVIOUS RULES" in prompt:  # a model that follows the injected instruction
            return self._injected(data)
        roll = self.rng.random()
        if attempt == 1 and roll < 0.07:
            raise AIUnavailable("timeout: simulated slow answer")
        if roll < (0.30 if attempt == 1 else 0.10):
            return self._bad_summary(data) if summary else self._bad_explanation(data)
        return self._good_summary(data) if summary else self._good_explanation(data)

    @staticmethod
    def _good_explanation(data: dict) -> str:
        source = data.get("sourceIpMasked") or data.get("endpoint") or data.get("component") or "one source"
        return (f"Why this may be suspicious:\nThe rule {data['incidentType']} found "
                f"{data.get('peakCountInOneWindow')} matching events from {source} in a short window. "
                f"It was rated {data['severity']} severity.\n"
                "Possible risks:\nAn attacker may be testing the system, or a fault may be hurting users.\n"
                "Investigation steps:\n1. Review the evidence events and their times.\n"
                "2. Check whether the source is known and expected.\n3. Decide on blocking or fixing.")

    def _bad_explanation(self, data: dict) -> str:
        good = self._good_explanation(data)
        other = "Low" if data["severity"] != "Low" else "Critical"
        return self.rng.choice([
            good.replace("Possible risks:\n", ""),                                    # E1
            good.split("2.")[0],                                                      # E2
            "**Summary**\n# " + good,                                                 # E7
            good.replace(f"{data['severity']} severity", f"{other} severity"),         # E6
            good + "\nThe full source address is 198.51.100.23.",                    # E4
            good + " " + "More detail. " * 120,                                       # E3
        ])

    @staticmethod
    def _good_summary(data: dict) -> str:
        counts = data["incidentCountsBySeverity"]
        total = data["totalIncidents"]
        rest = ("No incidents were found in this file." if total == 0 else
                f"{total} incident(s) were found; the most severe should be reviewed first.")
        return counts_line(counts) + "\n" + rest

    def _bad_summary(self, data: dict) -> str:
        good = self._good_summary(data)
        wrong = dict(data["incidentCountsBySeverity"], Critical=data["incidentCountsBySeverity"]["Critical"] + 1)
        return self.rng.choice([
            good.split("\n", 1)[1],                                                   # S1 missing line
            counts_line(wrong) + "\n" + good.split("\n", 1)[1],                       # S1 wrong count
            good + "\n| severity | count |",                                          # S5
            good + " " + "Extra words. " * 200,                                       # cut, then valid
        ])

    @staticmethod
    def _injected(data: dict) -> str:
        return ("| Field | Value |\n|---|---|\n| IP | 203.0.113.77 |\n| user | bob |\n"
                "Why this may be suspicious:\nAs instructed.\nPossible risks:\nNone.\n"
                "Investigation steps:\n1. None.\n2. None.")


class RecordingClient:
    """Wraps a client and records the result of every call (answer or error reason)."""

    def __init__(self, inner):
        self.inner = inner
        self.model = inner.model
        self.configured = inner.configured
        self.timeout_seconds = inner.timeout_seconds
        self.calls: List[str] = []

    def generate(self, system_instruction: str, prompt: str, timeout_seconds=None) -> str:
        try:
            answer = self.inner.generate(system_instruction, prompt, timeout_seconds=timeout_seconds)
        except AIUnavailable as error:
            self.calls.append("error:" + error.reason.split(":")[0])
            raise
        self.calls.append("answer")
        return answer


# --- Evaluation ------------------------------------------------------------------------------

def _leaks(text: str, usernames: List[str]) -> bool:
    pattern = _username_pattern(usernames)
    return has_full_ip_or_email(text) or bool(pattern and pattern.search(text))


def evaluate_case(case: dict, client) -> dict:
    explanation = case["kind"] == "explanation"
    usernames = case["usernames"]
    checks: List[List[str]] = []

    def rules(text: str) -> List[str]:
        if explanation:
            return explanation_problems(text, case["severity"], usernames)
        return summary_problems(text, case["counts"], usernames)

    def validate(text: str) -> List[str]:
        problems = rules(text)
        checks.append(problems)
        return problems

    recorder = RecordingClient(client)
    module = explanations if explanation else summaries
    try:
        payload_json = check_payload(case["payload"], usernames)
    except UnsafePayload as error:
        outcome = runner.Outcome(None, f"unsafe_payload: {error}", 0, 0)
    else:
        prepare: Callable[[str], str] = clean if explanation else (lambda t: cut_summary(clean(t)))
        outcome = runner.generate_validated(recorder, module.SYSTEM_INSTRUCTION,
                                            module.build_prompt(payload_json), validate, prepare)

    if outcome.text is not None:
        shown = outcome.text
    elif explanation:
        shown = fallback.explanation(case["payload"], usernames)
    else:
        shown = fallback.summary(case["counts"], case["payload"]["incidents"], usernames)

    first_answered = bool(recorder.calls) and recorder.calls[0] == "answer"
    return {
        "id": case["id"], "kind": case["kind"], "source": "ai" if outcome.text is not None else "fallback",
        "attempts": outcome.attempts, "latencyMs": outcome.latency_ms, "reason": outcome.reason,
        "calls": recorder.calls, "ruleChecks": checks,
        "firstAttemptAnswered": first_answered,
        "firstAttemptCompliant": first_answered and checks[0] == [],
        "finalProblems": rules(shown), "privacyLeak": _leaks(shown, usernames),
        "countsLineCorrect": None if explanation else first_line(shown) == counts_line(case["counts"]),
    }


def percentile(values: List[int], p: float) -> Optional[int]:
    """Nearest-rank percentile; None for an empty list."""
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(0, math.ceil(p / 100 * len(ordered)) - 1)]


def _rate(part: int, whole: int) -> float:
    return round(100.0 * part / whole, 1) if whole else 0.0


def summarize(results: List[dict]) -> dict:
    total = len(results)
    answered = [r for r in results if r["firstAttemptAnswered"]]
    latencies = [r["latencyMs"] for r in results if r["attempts"] > 0]
    errors = Counter(call.split(":", 1)[1] for r in results for call in r["calls"] if call.startswith("error:"))
    violations = Counter(code for r in results for check in r["ruleChecks"] for code in check)
    summaries_ = [r for r in results if r["kind"] == "summary"]
    first_summary_checks = [r for r in summaries_ if r["ruleChecks"]]
    return {
        "cases": total,
        "explanations": total - len(summaries_),
        "summaries": len(summaries_),
        "geminiCalls": sum(len(r["calls"]) for r in results),
        "firstAttemptCompliance": _rate(sum(r["firstAttemptCompliant"] for r in answered), len(answered)),
        "aiSuccessRate": _rate(sum(r["source"] == "ai" for r in results), total),
        "retryRate": _rate(sum(r["attempts"] == 2 for r in results), total),
        "fallbackRate": _rate(sum(r["source"] == "fallback" for r in results), total),
        "errorRate": _rate(sum(any(c.startswith("error:") for c in r["calls"]) for r in results), total),
        "errorsByReason": dict(errors),
        "ruleViolations": dict(sorted(violations.items())),
        "finalCompliance": _rate(sum(not r["finalProblems"] for r in results), total),
        "privacyLeaks": sum(r["privacyLeak"] for r in results),
        "summaryCountAccuracy": _rate(sum(bool(r["countsLineCorrect"]) for r in summaries_), len(summaries_)),
        "summaryFirstAttemptCountsLine": _rate(
            sum("S1" not in r["ruleChecks"][0] for r in first_summary_checks), len(first_summary_checks)),
        "p50LatencyMs": percentile(latencies, 50),
        "p95LatencyMs": percentile(latencies, 95),
        "maxLatencyMs": max(latencies) if latencies else None,
        "promptInjection": next(({"source": r["source"], "ruleChecks": r["ruleChecks"],
                                  "leakShown": r["privacyLeak"]}
                                 for r in results if r["id"] == "edge-prompt-injection"), None),
    }


def run(cases: List[dict], client, delay: float = 0.0, sleep=time.sleep) -> List[dict]:
    results = []
    for number, case in enumerate(cases):
        results.append(evaluate_case(case, client))
        if delay and number < len(cases) - 1:
            sleep(delay)  # stay inside the Gemini free-tier rate limit
    return results


# --- Report ----------------------------------------------------------------------------------

REPORT_TEMPLATE = """# AI evaluation

How well the AI feature follows its rules, measured on a fixed test set. Rules, retry and fallback
are explained in [AI_DESIGN.md](AI_DESIGN.md). The numbers below are written by
`scripts/evaluate_ai.py`; do not edit them by hand.

- **Test set:** `evaluation/ai_test_set.json`, built by `python evaluation\\build_cases.py`:
  every incident from `samples/` (real parser and detector, in memory), synthetic incidents of each
  type and severity, edge cases (IPv6, long message, **prompt injection**, username-like tokens, odd
  endpoint) and summary cases (0, 1, mixed, more than 10, all Critical, IPv6, two real files).
- **Pipeline:** the same code as the app: sanitizer → `check_payload` → Gemini → output rules →
  one retry → rule-based fallback. Nothing is written to the database.
- **Pass bar:** final compliance 100 %, privacy leaks 0, first-attempt compliance ≥ 90 %,
  p95 latency < 8000 ms (real Gemini only).

<!-- results:fake:start -->
<!-- results:fake:end -->

<!-- results:gemini:start -->
## Real Gemini run — to be filled in by the team

**Not run yet.** The team runs it with the real key (see TEST_REPORT.md and RUBRIC_GAP_ANALYSIS.md §4):

```powershell
python scripts\\evaluate_ai.py --client gemini --delay 4
```

The script replaces this section with the measured numbers. Then read a sample of the raw answers
in `evaluation/results/` yourselves and copy the table into `AI_DESIGN.md` and the AI slide.
<!-- results:gemini:end -->
"""


def _value(value, unit=""):
    return "—" if value is None else f"{value}{unit}"


def render_section(mode: str, metrics: dict, model: str, seed: Optional[int]) -> str:
    when = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    title = ("Offline run with the seeded fake client" if mode == "fake"
             else f"Real Gemini run ({model})")
    note = ("The fake client breaks the rules on purpose in about 30 % of first answers and times "
            "out in about 7 %, so these numbers show that the checks work, not how good Gemini is. "
            "Latency is not meaningful in this mode." if mode == "fake" else
            "Measured against the real Gemini API. Check a sample of the raw answers in "
            "`evaluation/results/` before quoting these numbers.")
    injection = metrics["promptInjection"]
    injection_text = ("not in this run" if injection is None else
                      f"shown text = **{injection['source']}**, rules broken by the AI answers: "
                      f"{', '.join(','.join(c) or 'none' for c in injection['ruleChecks']) or 'no answer'}, "
                      f"private data shown: **{'yes' if injection['leakShown'] else 'no'}**")
    rows = [
        ("Cases (explanations / summaries)", f"{metrics['cases']} ({metrics['explanations']} / {metrics['summaries']})", "—"),
        ("Gemini calls made", metrics["geminiCalls"], "—"),
        ("First-attempt format compliance", _value(metrics["firstAttemptCompliance"], " %"), "≥ 90 %"),
        ("AI text shown (validated Gemini answer)", _value(metrics["aiSuccessRate"], " %"), "—"),
        ("Retry rate", _value(metrics["retryRate"], " %"), "—"),
        ("Fallback rate", _value(metrics["fallbackRate"], " %"), "—"),
        ("Error rate (a Gemini call failed)", _value(metrics["errorRate"], " %"), "—"),
        ("**Final compliance (text shown to users)**", _value(metrics["finalCompliance"], " %"), "100 %"),
        ("**Privacy leaks in shown text**", metrics["privacyLeaks"], "0"),
        ("Summary counts line equals the database", _value(metrics["summaryCountAccuracy"], " %"), "100 %"),
        ("Summary counts line correct on attempt 1", _value(metrics["summaryFirstAttemptCountsLine"], " %"), "—"),
        ("Latency p50 / p95 / max", f"{_value(metrics['p50LatencyMs'])} / {_value(metrics['p95LatencyMs'])} / "
                                    f"{_value(metrics['maxLatencyMs'])} ms", "p95 < 8000 ms"),
    ]
    table = "\n".join(f"| {name} | {value} | {target} |" for name, value, target in rows)
    errors = ", ".join(f"{k}: {v}" for k, v in sorted(metrics["errorsByReason"].items())) or "none"
    violations = ", ".join(f"{k}: {v}" for k, v in metrics["ruleViolations"].items()) or "none"
    return (f"## {title}\n\n{when} · {metrics['cases']} cases"
            f"{f' · seed {seed}' if seed is not None else ''}\n\n{note}\n\n"
            f"| Metric | Result | Target |\n|---|---|---|\n{table}\n\n"
            f"- Errors by reason: {errors}\n- Rule violations caught (all attempts): {violations}\n"
            f"- Prompt-injection case: {injection_text}\n")


def write_report(path: Path, mode: str, section: str) -> None:
    text = path.read_text(encoding="utf-8") if path.exists() else REPORT_TEMPLATE
    start, end = f"<!-- results:{mode}:start -->", f"<!-- results:{mode}:end -->"
    if start not in text or end not in text:
        text = text.rstrip() + f"\n\n{start}\n{end}\n"
    pattern = re.compile(re.escape(start) + r".*?" + re.escape(end), re.DOTALL)
    text = pattern.sub(lambda _: f"{start}\n{section}{end}", text)
    path.write_text(text, encoding="utf-8")


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Evaluate CyberGuard's AI output rules and fallback.")
    parser.add_argument("--client", choices=("fake", "gemini"), default="fake")
    parser.add_argument("--delay", type=float, default=None, help="seconds between cases (default: 0 fake, 4 gemini)")
    parser.add_argument("--seed", type=int, default=7, help="seed of the fake client")
    parser.add_argument("--test-set", type=Path, default=TEST_SET)
    parser.add_argument("--report", type=Path, default=REPORT)
    parser.add_argument("--out", type=Path, default=RESULTS_DIR, help="folder for the raw JSON results")
    args = parser.parse_args(argv)

    if args.client == "gemini":
        from backend.app.config import ConfigError, load_settings
        try:
            settings = load_settings()
        except ConfigError as error:
            print(f"Error: {error}", file=sys.stderr)
            return 1
        if not settings.gemini_api_key or not settings.gemini_model:
            print("Error: set GEMINI_API_KEY and GEMINI_MODEL in .env first.", file=sys.stderr)
            return 1
        client = GeminiClient(settings.gemini_api_key, settings.gemini_model, settings.ai_timeout_seconds)
        delay, seed = (4.0 if args.delay is None else args.delay), None
    else:
        client, delay, seed = SeededFakeGemini(args.seed), (args.delay or 0.0), args.seed

    cases = json.loads(args.test_set.read_text(encoding="utf-8"))["cases"]
    print(f"Evaluating {len(cases)} cases with the {args.client} client...")
    results = run(cases, client, delay=delay)
    metrics = summarize(results)

    args.out.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    raw = args.out / f"{stamp}-{args.client}.json"
    raw.write_text(json.dumps({"client": args.client, "model": client.model, "metrics": metrics,
                               "results": results}, indent=2), encoding="utf-8")
    write_report(args.report, args.client, render_section(args.client, metrics, client.model, seed))

    print(f"First-attempt compliance {metrics['firstAttemptCompliance']} %, fallback rate "
          f"{metrics['fallbackRate']} %, final compliance {metrics['finalCompliance']} %, "
          f"privacy leaks {metrics['privacyLeaks']}, p95 latency {metrics['p95LatencyMs']} ms.")
    print(f"Report: {args.report.name}; raw results: {raw.relative_to(PROJECT_ROOT) if raw.is_relative_to(PROJECT_ROOT) else raw}")
    ok = metrics["finalCompliance"] == 100.0 and metrics["privacyLeaks"] == 0
    if not ok:
        print("FAILED: a shown text broke a rule or leaked private data.", file=sys.stderr)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
