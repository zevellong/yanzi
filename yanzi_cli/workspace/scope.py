"""Capture the originating window once. A delayed action must never retarget."""

import os
import re
from pathlib import Path

MAIN = os.environ.get("YANZI_MAIN", "%0")
if not re.fullmatch(r"%[0-9]+", MAIN):
    raise ValueError("Invalid main pane")


def directory(root, main):
    return root / ("w" + main[1:])


def state():
    return directory(Path(os.environ["YANZI_SOCKET"]).parent, MAIN)
