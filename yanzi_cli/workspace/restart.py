"""Pin source workspaces and hand off a confirmed reload to the original launcher."""

import json
import os
import re
import secrets
import select
import shutil
import subprocess
import sys
import time
from contextlib import ExitStack, suppress
from pathlib import Path

from yanzi_cli.agents import AGENTS, indexes
from yanzi_cli.workspace import hub, launch, scope, settings


def pin(root, lab):
    """Only copy runtime code from a checkout, never the project or a venv."""
    package = lab.parent
    if package.parent.name in ("site-packages", "dist-packages"):
        return lab
    target = root / "code" / package.name
    for sub in ("", "agents", "workspace", "preview"):
        folder = package / sub
        if folder.is_symlink():
            raise ValueError("Invalid source directory")
        dest = target / sub
        dest.mkdir(mode=0o700, parents=True, exist_ok=True)
        for src in folder.iterdir():
            if src.name.startswith(".") or (
                src.suffix not in (".py", ".txt", ".conf") and src.name != "yanzi"
            ):
                continue
            if src.is_symlink() or not src.is_file():
                raise ValueError("Invalid runtime source")
            shutil.copyfile(src, dest / src.name)
    return target / "workspace"


def preflight(lab):
    """Test the staged modules in a clean interpreter before retiring the old UI."""
    subprocess.run(
        [
            sys.executable,
            "-I",
            "-c",
            """
import sys
from pathlib import Path
lab = Path(sys.argv[1])
sys.path.insert(0, str(lab.parents[1]))
for folder in (lab, lab.parent / "agents", lab.parent / "preview"):
    for path in folder.glob("*.py"):
        compile(path.read_bytes(), str(path), "exec")
from yanzi_cli.workspace import control, hints, manager, open, turn_status
from yanzi_cli.preview import side_view
""",
            lab,
        ],
        capture_output=True,
        check=True,
        timeout=8,
    )


def context(root, main):
    path = scope.directory(root, main) / "picker.json"
    if path.is_file():
        return json.loads(path.read_text())
    return {}


def describe(root, w):
    """Derive restore arguments from the live window, never from a caption or a shell command."""
    if w.dead or (w.host == "codex" and not w.local):
        raise ValueError("Cannot reload a dead or external Codex window")
    cwd = hub.tm(root, "display", "-pt", w.main, "#{pane_current_path}")
    if not os.path.isabs(cwd) or not os.path.isdir(cwd) or not os.access(cwd, os.X_OK):
        raise ValueError("Missing working directory")
    sid = w.sid if w.host != "codex" or w.live_thread else ""
    if not indexes.ID.fullmatch(sid):
        sid = ""
    return dict(
        main=w.main,
        host=w.host,
        cwd=cwd,
        sid=sid,
        active=w.active,
        standalone=hub.tm(root, "display", "-pt", w.main, "#{@standalone}") == "1",
    )


def snapshot(root, rows):
    if not rows or sum(w.active for w in rows) != 1:
        raise ValueError("No active window")
    return [describe(root, w) for w in rows]


def request(root, rows, approved):
    # Called under the window lock after the modal has closed. Leave the old
    # server discoverable even if the new Python entry point cannot import.
    if not (root / "reload-supported").exists() or approved != snapshot(root, rows):
        raise ValueError("Workspace changed")
    path = root / "reload.json"
    data = dict(
        windows=approved,
        persistent=(root / "persistent").exists(),
        identity=(root / "identity").read_text(),
        nonce=secrets.token_hex(16),
    )
    settings.atomic(path, json.dumps(data))
    try:
        hub.promote(root)
        hub.tm(root, "detach-client")
    except Exception:
        path.unlink(missing_ok=True)
        raise


def validated_plan(root):
    path = root / "reload.json"
    if path.is_file() and not path.is_symlink() and path.stat().st_size < 1 << 20:
        plan = json.loads(path.read_text())
        if (
            isinstance(plan, dict)
            and isinstance(plan.get("persistent"), bool)
            and isinstance(plan.get("nonce"), str)
            and re.fullmatch(r"[a-f0-9]{32}", plan["nonce"])
            and plan.get("identity") == (root / "identity").read_text()
            and plan.get("windows") == snapshot(root, hub.windows(root, True))
        ):
            return plan
    raise ValueError("Workspace changed")


def pending(root):
    return root.name, validated_plan(root)["nonce"]


def finish(result, entry):
    """Only the outer launcher calls exec. No session text or CLI args travel in argv."""
    if isinstance(result, int):
        return result
    fd = os.memfd_create("yanzi-reload", flags=0)
    try:
        os.write(fd, json.dumps(result).encode())
        os.lseek(fd, 0, os.SEEK_SET)
        os.set_inheritable(fd, True)
        os.execv(
            sys.executable, [sys.executable, "-I", str(entry), "--reload-fd", str(fd)]
        )
    finally:
        os.close(fd)


def restore(fd, opts):
    if not 3 <= fd <= 0x7FFFFFFF or not os.readlink(f"/proc/self/fd/{fd}").startswith(
        "/memfd:yanzi-reload "
    ):
        raise ValueError("Invalid reload descriptor")
    with os.fdopen(fd, "rb") as f:
        name, nonce = json.loads(f.read(256))
    if not isinstance(name, str) or not re.fullmatch(r"yanzi-[a-z0-9_]{8}", name):
        raise ValueError("Invalid workspace")
    old = hub.runtime() / name
    if not hub.validate(old):
        raise ValueError("Invalid workspace")
    with hub.lock(old, "client", wait=False):
        plan = validated_plan(old)
        if hub.inspect(old) or plan["nonce"] != nonce:
            raise ValueError("Workspace changed")
        (old / "reload.json").unlink()
        if (
            Path((old / "codex-home").read_text())
            != Path(os.getenv("CODEX_HOME") or Path.home() / ".codex").resolve()
        ):
            raise ValueError("Different Codex home")
    try:
        records = []
        for item in plan["windows"]:
            host, sid, cwd = item["host"], item["sid"], item["cwd"]
            adapter = AGENTS[host]
            args = [adapter.resume, sid] if sid else list(adapter.new)
            if item["standalone"] and host == "codex":
                args.insert(0, "--no-daemon")
            records.append(
                (launch.build(host, args, opts, cwd), cwd, context(old, item["main"]))
            )
        spec, directory, picker = records[0]
        os.chdir(directory)
        os.environ["PWD"] = os.getcwd()
        return hub.start(
            spec, opts, directory=directory, picker=picker, restore=(old, plan, records)
        )
    except hub.ISSUES:
        if not hub.validate(old):
            raise
        return hub.attach(old, rollback=plan)


def retire(old, plan):
    # kill-server returns before the foreground CLIs release their locks.
    # Watch only the verified old primary PIDs, without signalling them.
    with ExitStack() as stack:
        poll = select.poll()
        alive = set()
        for item in plan["windows"]:
            if not item["sid"]:
                continue
            pid = int(hub.tm(old, "display", "-pt", item["main"], "#{pane_pid}"))
            with suppress(ProcessLookupError):
                fd = os.pidfd_open(pid)
                stack.callback(os.close, fd)
                alive.add(fd)
                poll.register(fd, select.POLLIN)
        hub.destroy(old)
        if (old / "mux").exists():
            raise ValueError("Old server did not exit")
        deadline = time.monotonic() + 3
        while alive and time.monotonic() < deadline:
            for fd, _ in poll.poll(100):
                poll.unregister(fd)
                alive.remove(fd)


def complete(root, old, plan, records):
    """Build all replacement windows before retiring the detached server."""
    from yanzi_cli.workspace import projects

    for spec, cwd, picker in records[1:]:
        hub.spawn(root, spec, cwd, picker, staged=True)
    rows = hub.windows(root)
    if len(rows) != len(plan["windows"]):
        raise ValueError("Missing window")
    active = next(i for i, item in enumerate(plan["windows"]) if item["active"])
    hub.activate(root, rows[active], connected=False, rows=rows)
    hub.badges(root, rows)
    hub.require_ready(
        root, {w.main: "" for w, (spec, _, _) in zip(rows, records) if not spec.sid}
    )
    with hub.lock(old, "client", wait=False), hub.lock(old, "operations"):
        if hub.inspect(old) or plan["windows"] != snapshot(old, hub.windows(old, True)):
            raise ValueError("Old workspace changed")
        # Move only markers belonging to working directories still in use.
        for item in plan["windows"]:
            path = Path(item["cwd"])
            if projects.temporary(str(path)):
                marker = old / ("scratch-" + path.name)
                if marker.is_file():
                    marker.rename(root / marker.name)
        if plan["persistent"]:
            hub.promote(root)
        retire(old, plan)
    # The old server is gone. A failed CLI must not prevent the remaining
    # windows from resuming. Unused reservations expire on their own.
    incomplete = False
    for w, (spec, cwd, _) in zip(rows, records):
        if not spec.sid:
            continue
        try:
            hub.tm(
                root,
                "respawn-pane",
                "-k",
                "-t",
                w.main,
                "-c",
                cwd.replace("#", "##"),
                "-e",
                "YANZI_HOST=" + spec.host,
                "-e",
                "YANZI_MAIN=" + w.main,
                "--",
                *spec.command,
            )
        except hub.ISSUES:
            incomplete = True
    try:
        hub.require_ready(
            root,
            {
                w.main: spec.sid if spec.local else ""
                for w, (spec, _, _) in zip(rows, records)
                if spec.sid
            },
        )
    except hub.ISSUES:
        incomplete = True
    return rows[active].host, incomplete
