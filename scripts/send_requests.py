"""Send ordinary signed-in requests to the API and print the status codes (MON-6).

Used for the live M2 trigger in RUNBOOK.md (RB-02): sign in, wait for Enter, then send N requests
to GET /api/v1/dashboard/stats. Stop PostgreSQL before pressing Enter, and the API answers
503 DATABASE_UNAVAILABLE, which raises the 5xx error rate. Nothing in the product is changed.

    python scripts\\send_requests.py --count 30
    python scripts\\send_requests.py --count 30 --url http://127.0.0.1:8001 --username analyst1

The password is typed in with getpass: it is never a command-line argument or an environment variable,
and it is never printed. The script only reads; it stores nothing.
"""
import argparse
import getpass
import sys
from collections import Counter
from typing import Callable, Dict, Optional

import httpx

DEFAULT_URL = "http://127.0.0.1:8001"
PACE_SECONDS = 0.2
MAX_COUNT = 500


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description="Send signed-in API requests (RB-02 live trigger).")
    parser.add_argument("--count", type=int, default=30, help=f"requests to send (1-{MAX_COUNT})")
    parser.add_argument("--url", default=DEFAULT_URL, help="backend base URL (no path)")
    parser.add_argument("--username", default=None, help="sign-in name (asked for if omitted)")
    args = parser.parse_args(argv)
    if not 1 <= args.count <= MAX_COUNT:
        parser.error(f"--count must be between 1 and {MAX_COUNT}")
    if not args.url.startswith(("http://", "https://")):
        parser.error("--url must start with http:// or https://")
    return args


def sign_in(client: httpx.Client, username: str, password: str) -> bool:
    response = client.post("/api/v1/auth/login", json={"username": username, "password": password})
    return response.status_code == 200


def run(args, client: httpx.Client, ask: Callable[[str], str], secret: Callable[[str], str],
        wait: Callable[[str], str], out=sys.stdout, pace: float = PACE_SECONDS,
        sleep: Callable[[float], None] = None) -> int:
    import time

    sleep = sleep or time.sleep
    username = args.username or ask("Sign-in name: ").strip().lower()
    password = secret("Password (typed, not shown): ")
    if not sign_in(client, username, password):
        print("Sign-in failed. Check the name and password, then run the script again.", file=out)
        return 1
    print(f"Signed in as {username}.", file=out)
    wait(f"Press Enter to send {args.count} requests (stop PostgreSQL first for the live M2 trigger)...")

    codes: Counter = Counter()
    for number in range(args.count):
        try:
            status = client.get("/api/v1/dashboard/stats").status_code
        except httpx.HTTPError as error:
            status = f"no answer ({type(error).__name__})"
        codes[status] += 1
        if number < args.count - 1:
            sleep(pace)
    summary = ", ".join(f"{code}: {count}" for code, count in sorted(codes.items(), key=lambda x: str(x[0])))
    print(f"Sent {args.count} requests. Status codes: {summary}", file=out)
    errors = sum(count for code, count in codes.items() if not (isinstance(code, int) and code < 500))
    return 0 if errors == 0 else 2


def main(argv=None) -> int:
    args = parse_args(argv)
    with httpx.Client(base_url=args.url, timeout=10) as client:
        try:
            return run(args, client, ask=input, secret=getpass.getpass, wait=input)
        except KeyboardInterrupt:
            print("\nStopped.")
            return 130


if __name__ == "__main__":
    sys.exit(main())
