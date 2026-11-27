"""Run a command and write its combined output to a UTF-8 log file.

PowerShell's redirection renders stderr as error records, which produces noisy
logs; this helper keeps the raw text so the files under docs/checks are exactly
what the tool printed.

Usage: python scripts/run_check.py <log path> -- <command> [args...]
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path


def main(argv: list[str]) -> int:
    log_path = Path(argv[1])
    rest = argv[2:]
    if rest and rest[0] == "--":
        rest = rest[1:]
    log_path.parent.mkdir(parents=True, exist_ok=True)
    result = subprocess.run(rest, capture_output=True, text=True, encoding="utf-8", errors="replace")
    combined = result.stdout + result.stderr
    log_path.write_text(combined, encoding="utf-8")
    print(combined, end="")
    print(f"[{log_path.name}] exit={result.returncode}")
    return result.returncode


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
