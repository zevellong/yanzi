"""Validate the short Yanzi invocation before starting tmux or a shared daemon."""

from yanzi_cli.workspace.i18n import translator

# Explicit --codex bypasses this list so new upstream options remain accessible.
FLAGS = frozenset(
    """
--no-daemon --yolo --dangerously-bypass-approvals-and-sandbox
--dangerously-bypass-hook-trust --approve-for-me --no-alt-screen --search
--full-auto --oss --worktree --strict-config --cloud --all --last
--include-non-interactive
""".split()
)
OPTIONS = frozenset(
    """
-c --config --enable --disable --remote --remote-auth-token-env --env -i --image
-m --model --local-provider -p --profile -s --sandbox -C --cd --add-dir
-a --ask-for-approval
""".split()
)
TYPOS = {
    "setting": "settings",
    "setings": "settings",
    "key": "keys",
    "docter": "doctor",
    "doctro": "doctor",
    "agent": "agents",
    "resum": "resume",
    "version": "--version",
}


def validate(args, lang):
    tr = translator(lang)
    if len(args) == 1 and args[0] in TYPOS:
        return tr("你可能想运行 ", "Did you mean ") + "yanzi " + TYPOS[args[0]] + "?"
    values = iter(args)
    for word in values:
        if word == "--":
            break
        if not word.startswith("-") or word == "-":
            continue
        name, eq, _ = word.partition("=")
        if name in OPTIONS:
            if not eq and next(values, None) is None:
                return tr("缺少参数值 ", "Missing value for ") + name
        elif name not in FLAGS or eq:
            return tr(
                "未识别的参数。查看 yanzi --help，或用 yanzi --codex ... 直接传参。",
                "Unknown option. See yanzi --help or pass it through with yanzi --codex ...",
            )
    return None


def help_text(lang):
    tr = translator(lang)
    rows = [
        (
            "[agents]",
            "选择 Agent 和会话，s 打开设置",
            "Choose agent and session, s for settings",
        ),
        ("new", "在当前目录新建会话", "Start here with the default agent"),
        ("resume ID", "恢复 Codex 会话", "Resume a Codex session"),
        ("--codex [args]", "原样传递 Codex 参数", "Pass arguments to Codex"),
        ("--codex agents", "打开 Codex 会话管理", "Open Codex Command Center"),
        ("--no-daemon", "不用共享 Codex 后台", "Run Codex without its daemon"),
        ("--claude [args]", "运行 Claude Code，支持 new 或 --resume", "Run Claude Code with new or --resume"),
        (
            "--agy [args]",
            "运行 agy，支持 new 或 --continue",
            "Run agy with optional new or --continue",
        ),
        (
            "--web [args]",
            "浏览器模式，--web --help 查看 SSH 用法",
            "Browser mode, see --web --help for SSH",
        ),
        ("mcp", "启动标准输入输出 MCP 服务", "Serve MCP over stdio"),
        ("mcp --skill", "输出预览技能 SKILL.md", "Print the preview SKILL.md"),
        ("doctor [--json]", "检查本地环境", "Check the local environment"),
        ("doctor --clean", "清理失联工作区", "Clean stale workspaces"),
        ("settings", "偏好设置", "Preferences"),
        ("keys", "自定义快捷键", "Key bindings"),
        ("-v, --version", "查看版本", "Show the version"),
    ]
    return "\n".join(
        [
            tr(
                "Yanzi · 终端 Agent CLI 的 Vim 风格阅读和预览",
                "Yanzi · Vim-style reading and previews for terminal agents",
            ),
            "",
            *(f"  yanzi {cmd:<20}{tr(zh, en)}" for cmd, zh, en in rows),
            "",
            tr(
                "  F6 切换模式   i 输入   Tab 切换区域   f 链接   ? 帮助",
                "  F6 Toggle mode   i Input   Tab Switch pane   f Links   ? Help",
            ),
            tr(
                "  t 目录   F 全屏   p 切换视图   o 打开   O 选择应用   Q 退出",
                "  t Files   F Fullscreen   p Switch view   o Open   O Open with   Q Quit",
            ),
            tr("  A 管理 Agent   < > 切换窗口", "  A Agent windows   < > Switch windows"),
            tr(
                "  Codex 输出    [ ] 问答   { } 章节   # 目录   a 历史",
                "  Codex Output    [ ] Answers   { } Sections   # Headings   a History",
            ),
        ]
    )
