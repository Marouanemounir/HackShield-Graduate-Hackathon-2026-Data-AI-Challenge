"""SPEC-00 AC-14 : CLI."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path


def test_ac14_cli_version_prints_version_and_exits_0(repo_root: Path) -> None:
    proc = subprocess.run(
        [sys.executable, "-m", "vericlaim.cli", "--version"],
        capture_output=True,
        text=True,
        cwd=repo_root,
        timeout=60,
    )
    assert proc.returncode == 0, proc.stderr[-500:]
    assert "0.1.0" in proc.stdout
