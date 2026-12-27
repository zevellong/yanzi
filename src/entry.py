"""Launch the same isolated Python script for source and wheel installs."""

import os
import sys
from pathlib import Path


def main():
    script = Path(__file__).with_name("yanzi")
    os.execv(sys.executable, [sys.executable, "-I", str(script), *sys.argv[1:]])
