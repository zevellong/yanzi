"""Standalone document preview for Yanzi and the local Chafa command."""
import argparse
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

BASE = Path(__file__).resolve().parent
VIEW = BASE / "side_view.py"
from yanzi_cli.preview import render as RENDER

REMOTE = bool(os.getenv("SSH_TTY") or os.getenv("SSH_CONNECTION"))


def write(req, data):
    with tempfile.NamedTemporaryFile(mode="w", dir=req.parent, delete=False) as f:
        json.dump(data, f)
    os.replace(f.name, req)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--mode",
        choices=["auto", "text", "tty"],
        default="auto",
    )
    parser.add_argument("--doctor", action="store_true")
    parser.add_argument(
        "--image",
        action="store_true",
        help="Return an on-host raster path for one file",
    )
    parser.add_argument("--page", type=int, default=1)
    parser.add_argument("paths", nargs="*")
    args = parser.parse_args()
    if args.doctor:
        print(
            "Python", sys.version.split()[0], sys.platform, "SSH" if REMOTE else "local"
        )
        for name in ["rich", "PIL", "PySide6", "dbus"]:
            print(name, "ok" if importlib.util.find_spec(name) else "unavailable")
        for name in ["tmux", "chafa", "pdftoppm", "pdfinfo", "pdftotext"]:
            print(name, shutil.which(name) or "unavailable")
        return
    paths = []
    for name in args.paths or ["."]:
        p = Path(name).expanduser().resolve(strict=True)
        if not (p.is_file() or p.is_dir()):
            raise ValueError("Only regular files and folders are supported")
        paths.append(p)
    if args.image:
        if len(paths) != 1 or args.page < 1:
            raise ValueError("Select one file and a positive page number")
        folder = Path(tempfile.mkdtemp(prefix="side-render-"))
        try:
            image = RENDER.picture(paths[0], folder, args.page)
            if image == paths[0]:
                folder.rmdir()
            else:
                for f in folder.iterdir():
                    if f != image:
                        f.unlink()
            print(
                json.dumps(
                    {"image": str(image), "temporary": image != paths[0]},
                    ensure_ascii=False,
                )
            )
        except BaseException:
            shutil.rmtree(folder, ignore_errors=True)
            raise
        return
    if args.mode == "tty":
        if os.name != "posix" or not (sys.stdin.isatty() and sys.stdout.isatty()):
            raise ValueError("A POSIX terminal is required")
        with tempfile.TemporaryDirectory(prefix="side-tty-") as folder:
            req = Path(folder) / "view.json"
            write(req, {"parent": 0, "paths": list(map(str, paths)), "seq": 0})
            sys.argv = [str(VIEW), "--tty", str(req)]
            from yanzi_cli.preview import side_view
            side_view.main()
        return
    if args.mode == "auto":
        print("Text preview only.")
    for p in paths:
        print(RENDER.safe(p))
        try:
            print(RENDER.safe(RENDER.summary(p)))
        except (ValueError, OSError, subprocess.SubprocessError) as exc:
            print("Cannot extract text:", RENDER.safe(exc))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.SubprocessError, ImportError) as e:
        sys.exit("Side: " + RENDER.safe(e))
