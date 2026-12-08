#!/usr/bin/env python3
"""Run one non-overlapping, bounded ApplyPilot cycle under launchd."""

import argparse
import fcntl
import os
import subprocess
import sys

from applypilot.config import APP_DIR


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", choices=("greenhouse", "lever", "ashby"), action="append", required=True)
    parser.add_argument("--write-review-queue", action="store_true")
    args = parser.parse_args()

    os.umask(0o077)
    APP_DIR.mkdir(parents=True, exist_ok=True)
    with (APP_DIR / "scheduled-review.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("An ApplyPilot cycle is already running.")
            return 0

        python = [sys.executable, "-m", "applypilot"]
        discover = [value for source in args.source for value in ("--source", source)]
        review = [] if args.write_review_queue else ["--dry-run"]
        commands = (
            ["run", "discover", "--workers", "1", *discover],
            ["run", "score", "tailor", "pdf", "--workers", "1", "--limit", "10", "--score-limit", "40"],
            ["apply", "--limit", "10", *review],
        )
        for command in commands:
            try:
                result = subprocess.run(
                    python + command, timeout=3600, check=False, pass_fds=(lock.fileno(),),
                )
            except subprocess.TimeoutExpired:
                print(f"ApplyPilot {command[0]} exceeded the cycle timeout.", file=sys.stderr)
                return 1
            if result.returncode:
                return result.returncode

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
