"""Window-local render policy and coalescing for raster previews."""

import time
from typing import NamedTuple


class Profile(NamedTuple):
    label: str
    pixels: int
    pdf: int
    compression: int
    work: int
    colors: str

    def box(self, size):
        scale = min(1.0, self.pixels / max(size))
        return tuple(max(1, round(d * scale)) for d in size)


PROFILES = {
    "fast": Profile("Fast", 720, 800, 6, 2, "16"),
    "balanced": Profile("Balanced", 1280, 1400, 4, 5, "240"),
    "hd": Profile("HD", 2400, 2400, 1, 8, "full"),
}
MODES = ("auto", *PROFILES)
DEFAULTS = {
    "quality": "auto",
    "local_quality": "hd",
    "ssh_quality": "balanced",
    "progressive": True,
    "idle_upgrade_ms": 500,
    "diagnostics": False,
}


def preferences(raw):
    if not isinstance(raw, dict):
        raise ValueError("Expected a preview table")
    p = {k: raw.get(k, default) for k, default in DEFAULTS.items()}
    if (
        p["quality"] not in MODES
        or p["local_quality"] not in tuple(PROFILES)
        or p["ssh_quality"] not in tuple(PROFILES)
        or type(p["progressive"]) is not bool
        or type(p["diagnostics"]) is not bool
        or type(p["idle_upgrade_ms"]) is not int
        or not 100 <= p["idle_upgrade_ms"] <= 5000
    ):
        raise ValueError("Invalid preview settings")
    return p


class Quality:
    def __init__(self, prefs=None):
        self.configure(prefs or {})

    def configure(self, prefs):
        self.prefs = preferences(prefs)
        self.override = None

    @property
    def mode(self):
        return self.override or self.prefs["quality"]

    def cycle(self):
        self.override = MODES[(MODES.index(self.mode) + 1) % len(MODES)]

    def profile(self, remote, moving=False):
        name = self.mode
        if name == "auto":
            name = self.prefs["ssh_quality" if remote else "local_quality"]
        return PROFILES["fast" if moving and self.prefs["progressive"] else name]


class Motion:
    """Keep one target, with bounded latency even during a long key repeat."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.last = self.pending = self.upgrade = None

    def change(self, prefs):
        now = time.monotonic()
        if self.pending is None:
            self.pending = now
        if self.last is not None and now - self.last < 0.24 and prefs["progressive"]:
            self.upgrade = now + prefs["idle_upgrade_ms"] / 1000
        else:
            self.upgrade = None
        self.last = now

    def wait(self, view, remote):
        now = time.monotonic()
        if self.pending is not None:
            delay = (
                min(self.pending + 0.12, self.last + (0.055 if remote else 0.028)) - now
            )
            if delay > 0:
                return delay
            self.pending = None
        if self.upgrade is not None:
            if self.upgrade <= now:
                self.upgrade = None
                view.dirty = True
            elif view.quality.profile(remote) == PROFILES["fast"]:
                self.upgrade = None
            else:
                return self.upgrade - now
        return None


def log_frame(metrics, emitted):
    """Bound per-window diagnostics. No file names, selection or image content."""
    import json
    import os

    from yanzi_cli.workspace.scope import state

    try:
        path = state() / "frames.jsonl"
        with os.fdopen(
            os.open(
                path, os.O_CREAT | os.O_APPEND | os.O_WRONLY | os.O_NOFOLLOW, 0o600
            ),
            "a",
        ) as f:
            if os.fstat(f.fileno()).st_size >= 256 * 1024:
                f.truncate(0)
            print(
                json.dumps(dict(metrics, output_bytes=emitted, dropped=not emitted)),
                file=f,
            )
    except (OSError, KeyError):
        pass
