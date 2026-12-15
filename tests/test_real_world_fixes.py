"""Regression tests for bugs found while testing against real GitHub (docs/TEST_REPORT.md)."""
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).parents[1]


def test_redirected_output_does_not_crash_on_emoji(tmp_path):
    """Bug 1: on Windows a redirected stdout is cp1252, and printing ❓/❌/✅ raised UnicodeEncodeError."""
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONIOENCODING", "PYTHONUTF8")}
    env["PYTHONIOENCODING"] = "cp1252"  # what Windows gives a pipe or a log file
    done = subprocess.run([sys.executable, "main.py", "no_such_command"], cwd=ROOT, env=env,
                          capture_output=True, timeout=60)
    assert done.returncode == 0, done.stderr.decode("utf-8", "replace")
    assert "❓ Unknown command: no_such_command" in done.stdout.decode("utf-8")
