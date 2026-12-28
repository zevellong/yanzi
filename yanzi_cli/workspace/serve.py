"""Launch one browser-only workspace. No listener for normal terminal sessions."""

import ipaddress
import os
import pwd
import re
import secrets
import shutil
import signal
import socket
import subprocess
import sys
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from yanzi_cli.workspace.i18n import tr

LAB = Path(__file__).resolve().parent
HELP = """yanzi --web [--port N] [--no-open] [yanzi arguments...]

  yanzi --web
  yanzi --web new
  yanzi --web resume ID
  yanzi --web --port 7682 --claude
  yanzi --web --ssh-target user@example.org --ssh-port 2222
"""


def parse(args):
    port = 7681
    destination = ssh_port = None
    auto = bool(os.getenv("DISPLAY") or os.getenv("WAYLAND_DISPLAY"))
    remote = any(
        os.getenv(k) for k in ("SSH_TTY", "SSH_CONNECTION", "SSH_CLIENT", "SIDE_REMOTE")
    )
    while args:
        if args[0] in ("--help", "-h"):
            print(HELP)
            print(tr("仅监听 127.0.0.1，默认 7681。--port 0 自动选端口。"))
            print(tr("本地自动打开浏览器。--no-open 或 SSH 会打印登录方式。"))
            print(tr("SSH 跳板机或端口映射可用 --ssh-target 指定别名。"))
            print(tr("单次连接 · 关闭或刷新页面会退出工作区 · Ctrl+C 停止"))
            raise SystemExit(0)
        if args[0] == "--no-open":
            auto = False
        elif args[0] in ("--ssh-target", "--ssh-port"):
            option, args = args[0], args[1:]
            value = args[0] if args else ""
            if option == "--ssh-target":
                if not valid_destination(value):
                    sys.exit("yanzi --web: --ssh-target [user@]host")
                destination = value
            else:
                if (
                    not re.fullmatch("[0-9]{1,5}", value)
                    or not 1 <= int(value) <= 65535
                ):
                    sys.exit("yanzi --web: --ssh-port 1..65535")
                ssh_port = int(value)
            remote = True
        elif args[0] == "--port" or args[0].startswith("--port="):
            if args[0] == "--port" and len(args) > 1:
                args = args[1:]
                value = args[0]
            else:
                value = args[0].partition("=")[2]
            if not re.fullmatch("[0-9]{1,5}", value) or int(value) > 65535:
                raise SystemExit("yanzi --web: --port 0..65535")
            port = int(value)
        else:
            break
        args = args[1:]
    if args[:1] == ["--web"]:
        raise SystemExit("yanzi --web: duplicate --web")
    return port, auto and not remote, remote, args, destination, ssh_port


def valid_destination(value):
    # The printed line must be safe to paste in PowerShell and POSIX shells.
    return re.fullmatch(r"(?:[\w.][\w.-]*@)?[\w.:][\w.:-]*", value, re.ASCII)


def tunnel(port, destination=None, ssh_port=None):
    fields = os.getenv("SSH_CONNECTION", "").split()
    if not destination:
        host = socket.gethostname()
        if len(fields) == 4:
            try:
                addr = ipaddress.ip_address(fields[2].partition("%")[0])
                if not addr.is_unspecified and not addr.is_loopback:
                    host = str(addr)
            except ValueError:
                pass
            if ssh_port is None and re.fullmatch("[0-9]{1,5}", fields[3]):
                ssh_port = int(fields[3])
        destination = f"{pwd.getpwuid(os.getuid()).pw_name}@{host}"
    if not valid_destination(destination):
        return ""
    option = (
        f" -p {ssh_port}"
        if ssh_port and 1 <= ssh_port <= 65535 and ssh_port != 22
        else ""
    )
    return f"ssh -N{option} -L 127.0.0.1:{port}:127.0.0.1:{port} {destination}"


def announce(port, auto, remote, password, destination=None, ssh_port=None):
    address = f"127.0.0.1:{port}/"
    if remote:
        print(tr("1. 在本机另开 PowerShell 或终端，复制运行以下命令"))
        command = tunnel(port, destination, ssh_port)
        if command:
            print(f"\n{command}\n")
        else:
            print(tr("请用 yanzi --web --ssh-target 加本机 SSH 别名重新启动。"))
        print(tr("   登录 SSH 后保持窗口开启。已配置相同端口转发可跳过。"))
        if not destination:
            print(
                tr(
                    "   地址由服务端推断。如有跳板机或端口映射，可用 --ssh-target 指定本机 SSH 别名。"
                )
            )
        print(tr("2. 在本机浏览器打开"))
        print(f"\nhttp://{address}\n")
        print(tr("3. 使用本次网页登录信息（与 SSH 密码无关）"))
    else:
        print(f"yanzi   http://{address}")
    print(tr("   用户名  yanzi\n   密码    {password}").format(password=password))
    print(tr("\n单次连接 · 关闭或刷新页面会退出工作区 · Ctrl+C 停止"), flush=True)
    if auto:
        opener = shutil.which("xdg-open")
        if opener:
            try:
                # The browser drops userinfo from the visible address after login.
                return subprocess.Popen(
                    [opener, f"http://yanzi:{password}@{address}"],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
            except OSError:
                pass
        print(tr("请在本机浏览器打开上述地址。"), file=sys.stderr)


def serve(args):
    port, auto, remote, args, destination, ssh_port = parse(args)
    ttyd = shutil.which("ttyd")
    if not ttyd:
        sys.exit(tr("yanzi --web 需要 ttyd 1.7.7+ · 请运行 yanzi doctor"))
    password = secrets.token_urlsafe(18)
    # ttyd runs this argv directly only after the browser connects. No shell,
    # URL arguments, shared listener, or system-wide tmux configuration.
    cmd = [
        ttyd,
        "-i",
        "127.0.0.1",
        "-p",
        str(port),
        "-O",
        "-o",
        "-W",
        "-c",
        "yanzi:" + password,
        "-t",
        "titleFixed=yanzi",
        "-t",
        "enableSixel=true",
        "-t",
        "disableReconnect=true",
        "--",
        sys.executable,
        "-I",
        str(LAB / "yanzi"),
        *args,
    ]
    env = dict(os.environ, YANZI_BROWSER="1", YANZI_CLIENT_WEB="1")
    for k in (
        "TMUX",
        "TMUX_PANE",
        "KONSOLE_VERSION",
        "KONSOLE_DBUS_SESSION",
        "YANZI_SOCKET",
    ):
        env.pop(k, None)

    # ttyd logs both its credential and the command at startup. Only consume
    # readiness and never forward the raw log, even on launch errors.
    def stop(*_):
        raise KeyboardInterrupt

    for sig in (signal.SIGHUP, signal.SIGTERM):
        signal.signal(sig, stop)
    with subprocess.Popen(
        cmd,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        start_new_session=True,
    ) as server:
        ready = False
        opener = None
        try:
            for line in server.stderr:
                if not ready and (
                    found := re.search(rb"Listening on port:\s*(\d+)", line)
                ):
                    ready = True
                    opener = announce(
                        int(found[1]), auto, remote, password, destination, ssh_port
                    )
                if opener is not None:
                    opener.poll()
            code = server.wait()
            if not ready:
                sys.exit(
                    tr(
                        "yanzi --web 无法监听 127.0.0.1:{port} · 检查 ttyd 或尝试 --port 0"
                    ).format(port=port)
                )
            return code
        except KeyboardInterrupt:
            return 130
        finally:
            if server.poll() is None:
                server.terminate()
                try:
                    server.wait(timeout=4)
                except subprocess.TimeoutExpired:
                    server.kill()
