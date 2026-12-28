"""Explicit opt-in. Checks use isolated HOME and a private tmux per scenario."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
CHECKS = [
    p for p in sorted(HERE.glob("check*.py")) if p.stem != "check_image_stability"
]
CHECKS.append(HERE / "continuity.py")


@pytest.mark.integration
@pytest.mark.parametrize("script", CHECKS, ids=lambda p: p.stem)
def test_terminal(script):
    if not sys.platform.startswith("linux"):
        pytest.skip("Linux required")
    for name in ("tmux", "codex"):
        if not shutil.which(name, path="/usr/bin:/bin"):
            pytest.skip(f"Missing system tool: {name}")
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    subprocess.run([sys.executable, "-IBu", script], env=env, timeout=180, check=True)
