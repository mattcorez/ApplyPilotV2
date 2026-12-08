#!/usr/bin/env python3
"""Run one non-overlapping, bounded ApplyPilot cycle under launchd."""

import argparse
import fcntl
import json
import os
import subprocess
import sys
from datetime import datetime, timezone

from applypilot.config import APP_DIR


def _record_cycle(status: str, stage: str) -> None:
    path = APP_DIR / "review-cycle.json"
    staging = path.with_suffix(".tmp")
    staging.write_text(json.dumps({
        "status": status,
        "stage": stage,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }), encoding="utf-8")
    staging.replace(path)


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
        stages = ("Discover jobs", "Score jobs and prepare documents", "Prepare review queue")
        for stage, command in zip(stages, commands, strict=True):
            _record_cycle("running", stage)
            try:
                result = subprocess.run(
                    python + command, timeout=3600, check=False, pass_fds=(lock.fileno(),),
                )
            except subprocess.TimeoutExpired:
                _record_cycle("failed", stage)
                print(f"ApplyPilot {command[0]} exceeded the cycle timeout.", file=sys.stderr)
                return 1
            if result.returncode:
                _record_cycle("failed", stage)
                return result.returncode
        _record_cycle("success", stages[-1])

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
