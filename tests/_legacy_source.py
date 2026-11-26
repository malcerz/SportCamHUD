"""Load a historical module source that a parity test compares the current code against.

Some parity tests reference commits that existed only in the history before the 2026-11-06 baseline snapshot
(08af30a) and were never published. When the commit is absent the reference cannot be reconstructed; the test
is reported as BLOCKED (skipped with that reason) instead of comparing the current code with itself.
"""
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def legacy_source(commit: str, path: str) -> str:
    try:
        return subprocess.check_output(["git", "show", f"{commit}:{path}"], cwd=ROOT, text=True, encoding="utf-8",
                                       stderr=subprocess.DEVNULL)
    except (subprocess.CalledProcessError, OSError):
        pytest.skip(f"BLOCKED: reference {commit}:{path} is not in this repository's history "
                    "(pre-baseline commit, never published); legacy reference unavailable")
