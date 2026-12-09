"""Scan the project for secrets before committing or packaging (FR-29).

Checks:
  1. No file contains something that looks like a real secret: a Telegram bot token,
     a Google API key, a private key, or a PostgreSQL URL with a real-looking password.
  2. .gitignore ignores .env, and .env.example leaves every secret empty.
  3. If this is a git repository: .env is not tracked.

Run from the project folder:
    python scripts/security_check.py            # exit code 0 = clean, 1 = problems found

Skipped folders: .git, .venv/venv/env, site-packages, __pycache__, logs, uploads, Reference,
node_modules.
The real .env is skipped on purpose (it is meant to hold secrets) but must not be tracked.
A line with fake test data can be marked with the comment  # security-check: ignore
"""
import re
import subprocess
import sys
from pathlib import Path
from typing import List, Tuple

SKIP_DIRS = {".git", ".venv", "venv", "env", "site-packages", "__pycache__", "logs", "uploads",
             "Reference", "reference", "node_modules", ".pytest_cache"}
SKIP_FILES = {".env"}
TEXT_SUFFIXES = {".py", ".md", ".txt", ".ini", ".sql", ".html", ".css", ".js", ".json", ".log",
                 ".example", ".yml", ".yaml", ".toml", ".cfg", ".gitignore", ".gitattributes", ""}

SECRET_PATTERNS = [
    ("Telegram bot token", re.compile(r"\b\d{8,10}:[A-Za-z0-9_-]{35}\b")),
    ("Google API key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("private key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("database URL with password", re.compile(r"postgres(?:ql)?://[^:/\s\"'@]+:([^@\s\"']+)@")),
]
# Placeholder passwords used in docs and tests; they are not real secrets.
PLACEHOLDER_PASSWORDS = {"password", "your_password", "yourpassword", "YOURPASSWORD", "unused", "pass",
                         "secret", "changeme", "<password>", "PASSWORD", "test"}
SECRET_ENV_NAMES = ("GEMINI_API_KEY", "TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID")
IGNORE_MARKER = "security-check: ignore"


def project_files(root: Path):
    for path in root.rglob("*"):
        if not path.is_file() or path.name in SKIP_FILES:
            continue
        if any(part in SKIP_DIRS for part in path.relative_to(root).parts):
            continue
        if path.suffix.lower() in TEXT_SUFFIXES or path.name.startswith(".env"):
            yield path


def find_secrets(root: Path) -> List[Tuple[str, int, str]]:
    findings = []
    for path in project_files(root):
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except (UnicodeDecodeError, OSError):
            continue
        for number, line in enumerate(lines, start=1):
            if IGNORE_MARKER in line:
                continue
            for label, pattern in SECRET_PATTERNS:
                for match in pattern.finditer(line):
                    if label == "database URL with password" and match.group(1) in PLACEHOLDER_PASSWORDS:
                        continue
                    findings.append((str(path.relative_to(root)), number, label))
    return findings


def check_env_files(root: Path) -> List[str]:
    problems = []
    gitignore = root / ".gitignore"
    ignored = gitignore.read_text(encoding="utf-8").splitlines() if gitignore.exists() else []
    if ".env" not in [line.strip() for line in ignored]:
        problems.append(".gitignore does not ignore .env")

    example = root / ".env.example"
    if example.exists():
        for line in example.read_text(encoding="utf-8").splitlines():
            name, _, value = line.partition("=")
            if name.strip() in SECRET_ENV_NAMES and value.strip():
                problems.append(f".env.example: {name.strip()} must be empty")
    else:
        problems.append(".env.example is missing")
    return problems


def check_git_tracking(root: Path) -> List[str]:
    try:
        result = subprocess.run(["git", "ls-files", ".env"], cwd=root, capture_output=True, text=True,
                                timeout=10)
    except (OSError, subprocess.SubprocessError):
        return []  # git not installed: nothing to check
    if result.returncode == 0 and result.stdout.strip():
        return [".env is tracked by git: remove it with `git rm --cached .env`"]
    return []


def run(root: Path) -> List[str]:
    problems = [f"{file}:{line}: possible {label}" for file, line, label in find_secrets(root)]
    return problems + check_env_files(root) + check_git_tracking(root)


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    problems = run(root)
    if problems:
        print("Security check FAILED:")
        for problem in problems:
            print(f"  - {problem}")  # file and line only, never the secret itself
        return 1
    print("Security check passed: no secrets found, .env ignored, .env.example secrets empty.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
