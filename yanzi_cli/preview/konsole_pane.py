"""Open and reuse one independent Konsole view for this native Codex window."""

import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path

import dbus

BASE = Path(__file__).resolve().parent


def interface(path, kind):
    bus = dbus.SessionBus()
    obj = bus.get_object(os.environ["KONSOLE_DBUS_SERVICE"], path)
    return dbus.Interface(obj, "org.kde." + kind)


def window():
    return interface(os.environ["KONSOLE_DBUS_WINDOW"], "konsole.Window")


def save(path, record):
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as out:
        json.dump(record, out)
    os.replace(out.name, path)


def valid_view(sid, req):
    proc = interface("/Sessions/" + str(sid), "konsole.Session").processId()
    if proc <= 0:
        return False
    args = Path("/proc", str(proc), "cmdline").read_bytes().split(b"\0")
    return args[2:5] == [
        os.fsencode(BASE / "side_view.py"),
        b"--konsole",
        os.fsencode(req),
    ]


def dispatch(pid, paths, folder, prefer_left=False):
    path = paths[-1] if paths else Path.cwd()
    if not os.getenv("KONSOLE_DBUS_SERVICE") or os.environ.get("CV_NATIVE_PANE") == "0":
        return False
    W = window()
    left = int(os.environ["KONSOLE_DBUS_SESSION"].split("/")[-1])
    views = list(map(str, W.viewHierarchy()))
    # Session IDs may be reused. View IDs only increase. Never use one
    # as the other, and only move a newly created view with a confirmed PID.
    req = folder / "konsole-view.json"
    prior = json.loads(req.read_text()) if req.is_file() else {}
    sessions = list(map(int, W.sessionList()))
    if W.currentSession() not in (left, prior.get("session")):
        return False
    if prior.get("session") in sessions and prior.get("left") == left:
        split = prior["split"]
        if f"({split})[{prior['leftview']}|{prior['view']}]" in views and valid_view(
            prior["session"], req
        ):
            restore(W, prior)
            prior["recent"] = (
                prior.get("recent", []) + [[prior["seq"], prior["src"]]]
            )[-12:]
            prior.update(
                src=str(path), paths=list(map(str, paths)), seq=time.monotonic_ns()
            )
            save(req, prior)
            if not prefer_left:
                W.setCurrentView(prior["view"])
            return True
    if W.currentSession() != left:
        return False
    k = 0
    original = None
    for row in views:
        ids = list(map(int, re.findall(r"\d+", re.sub(r"\(\d+\)", "", row))))
        if sessions[k : k + len(ids)] == [left]:
            original = re.fullmatch(r"\((\d+)\)\[(\d+)\]", row)
            break
        k += len(ids)
    if not original:
        return False
    split, leftview = map(int, original.groups())
    if not W.setCurrentView(leftview) or W.currentSession() != left:
        W.setCurrentSession(left)
        return False
    paths = paths or [path]
    record = {
        "parent": int(pid),
        "src": str(path),
        "paths": list(map(str, paths)),
        "left": left,
        "leftview": leftview,
        "split": split,
        "seq": time.monotonic_ns(),
    }
    # Use only a fixed executable and a private request file. No text is sent to a shell.
    record["session"] = None
    save(req, record)
    k = interface("/org/kde/konsole", "KDBusService")
    k.CommandLine(
        [
            "konsole",
            "--new-tab",
            "--workdir",
            str(Path.home()),
            "-e",
            sys.executable,
            "-I",
            str(BASE / "side_view.py"),
            "--konsole",
            str(req),
        ],
        str(Path.home()),
        {},
    )
    for _ in range(70):
        new = set(map(str, W.viewHierarchy())) - set(views)
        if len(new) == 1:
            matched = re.fullmatch(r"\(\d+\)\[(\d+)\]", next(iter(new)))
            if matched:
                view = int(matched[1])
                sid = int(W.currentSession())
                if sid not in sessions and valid_view(sid, req):
                    if not W.moveView(view, split, 1):
                        return False
                    W.resizeSplits(split, [61.0, 39.0])
                    W.setCurrentView(leftview if prefer_left else view)
                    record["view"] = view
                    record["session"] = sid
                    save(req, record)
                    return True
        time.sleep(0.025)
    return False


def maximize_action():
    n = os.environ["KONSOLE_DBUS_WINDOW"].split("/")[-1]
    return interface("/konsole/MainWindow_" + n, "KMainWindow").activateAction(
        "toggle-maximize-current-view"
    )


def restore(W, ref):
    if W.currentSession() not in (ref["left"], ref["session"]):
        return
    widths = W.getSplitProportions(ref["split"])
    if len(widths) == 2 and min(widths) < 0.01:
        maximize_action()
        time.sleep(0.055)


def zoom(split, view, leftview):
    W = window()
    if f"({split})[{leftview}|{view}]" in W.viewHierarchy():
        maximize_action()


def hide(W, ref):
    if W.currentSession() not in (ref["left"], ref["session"]):
        return False
    if f"({ref['split']})[{ref['leftview']}|{ref['view']}]" not in W.viewHierarchy():
        return False
    restore(W, ref)
    if not W.setCurrentView(ref["leftview"]):
        return False
    maximize_action()
    return True
