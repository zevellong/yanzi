"""Static labels only. File contents, messages, paths and search text stay verbatim."""

import os

STATUS = {
    "completed": "已完成",
    "failed": "失败",
    "interrupted": "已中断",
    "inProgress": "进行中",
    "waitingOnApproval": "等待审批",
    "waitingOnUserInput": "等待输入",
}


EN = {
    "临时": "Temp",
    "临时卡片没有文件路径": "Temporary notes have no file path",
    "仅监听 127.0.0.1，默认 7681。--port 0 自动选端口。": "Loopback only (127.0.0.1), default port 7681. Use --port 0 for a free port.",
    "本地自动打开浏览器。--no-open 或 SSH 会打印登录方式。": "The browser opens automatically. SSH or --no-open prints login instructions.",
    "SSH 跳板机或端口映射可用 --ssh-target 指定别名。": "Use --ssh-target with an SSH alias for jump hosts or forwarded ports.",
    "单次连接 · 关闭或刷新页面会退出工作区 · Ctrl+C 停止": "One connection · closing or refreshing ends the workspace · Ctrl+C stops the server",
    "1. 在本机另开 PowerShell 或终端，复制运行以下命令": "1. In a new terminal or PowerShell on your local computer, run",
    "请用 yanzi --web --ssh-target 加本机 SSH 别名重新启动。": "Restart with yanzi --web --ssh-target followed by your local SSH alias.",
    "   登录 SSH 后保持窗口开启。已配置相同端口转发可跳过。": "   Keep this window open after login. Skip this step if the port is already forwarded.",
    "   地址由服务端推断。如有跳板机或端口映射，可用 --ssh-target 指定本机 SSH 别名。": "   The server guessed the destination. Override with --ssh-target and a local SSH alias if needed.",
    "2. 在本机浏览器打开": "2. Open this address in your local browser",
    "3. 使用本次网页登录信息（与 SSH 密码无关）": "3. Sign in with these one-time credentials (separate from SSH)",
    "   用户名  yanzi\n   密码    {password}": "   Username  yanzi\n   Password  {password}",
    "\n单次连接 · 关闭或刷新页面会退出工作区 · Ctrl+C 停止": "\nOne connection · closing or refreshing ends the workspace · Ctrl+C stops the server",
    "请在本机浏览器打开上述地址。": "Open the address above in your local browser.",
    "yanzi --web 需要 ttyd 1.7.7+ · 请运行 yanzi doctor": "yanzi --web requires ttyd 1.7.7+ · run yanzi doctor",
    "yanzi --web 无法监听 127.0.0.1:{port} · 检查 ttyd 或尝试 --port 0": "yanzi --web cannot listen on 127.0.0.1:{port} · check ttyd or try --port 0",
    "没有可用的标记": "Mark unavailable",
    "没有关闭的文件": "No closed files",
    "没有上个标签": "No previous tab",
    "无法刷新文件": "Cannot reload file",
    "复制目标": "Copy target",
    "多选文件": "Select files",
    "i 输入": "i Input",
    "q 收起": "q Hide",
    "Esc 取消": "Esc Cancel",
    "Enter 查找": "Enter Find",
    "Ctrl+U 清空": "Ctrl+U Clear",
    "y 复制": "y Copy",
    "hjkl 移动": "hjkl Move",
    "V 行选": "V Lines",
    "o 换端": "o Swap",
    "Enter 打开": "Enter Open",
    "h/l 层级": "h/l Navigate",
    "p 版面": "p Layout",
    "p 正文": "p Text",
    "f 链接": "f Links",
    "当前画面没有可选链接": "No selectable links on screen",
    "输入字母 · Esc 取消": "Type letters · Esc Cancel",
    "链接已变化，请重新按 f": "Links changed · press f again",
    "无法读取链接": "Cannot read links",
    "v 选区": "v Select",
    "o 默认": "o Open",
    "O 选择": "O Choose",
    "c 路径": "c Path",
    "Alt+F 放大": "Alt+F Zoom",
    "H/L 标签": "H/L Tabs",
    "x 关页": "x Close",
    "/ 查找": "/ Find",
    "t 返回": "t Back",
    "t 目录": "t Tree",
    "  ? 帮助": "  ? Help",
    "目录  ": "Folder  ",
    "字符": "Symbols",
    "V 行": "V Lines",
    "v 字符": "v Text",
    "复制失败": "Copy failed",
    "已复制到剪贴板": "Copied",
    "已写入 tmux · 已请求终端复制 · 未生效可用 Shift+拖选": "Saved in tmux · clipboard requested · try Shift+drag if needed",
    "帮助暂时不可用": "Help unavailable",
    "文字用 v 选择 · c 复制路径": "v Select text · c Copy path",
    "Sixel 编码失败，已切换字符显示": "Sixel failed · using symbols",
    "窗口宽度变化 · 已清除选区": "Width changed · selection cleared",
    "预览失败，请检查图形渲染依赖": "Preview failed · check rendering tools",
    "已切换正文": "Showing text",
    "已切换正文 · o 打开原件": "Showing text · o Open original",
    "已请求终端复制路径 (OSC 52)": "Clipboard requested (OSC 52)",
    "复制失败，请检查系统剪贴板": "Copy failed · check system clipboard",
    "当前终端不启动外部程序，按 c 复制路径": "External apps unavailable · c Copy path",
    "请选择打开程序": "Choose an application",
    "已请求系统打开": "Open requested",
    "缺少桌面选择器支持，按 c 复制路径": "No app chooser · c Copy path",
    "找不到文件或指定的程序，请检查打开方式": "File or application unavailable",
    "文件已变更、不可打开或桌面服务不可用": "File changed or desktop unavailable",
    "网页没有本地目录": "No local directory for this URL",
    "无法提取正文": "Text extraction failed",
    "链接无效": "Invalid link",
    "该标题有多个目标，请选择明确的链接": "Ambiguous link · select a unique target",
    "已占满终端": "Already fullscreen",
    "行 ": "Line ",
    "原页": "Untrimmed",
    "(空文件)": "(Empty file)",
    "超出预览范围 · o 打开原件": "Beyond preview · o Open",
    "未找到 ": "Not found: ",
    "已复制路径  ": "Copied path  ",
    "网页需要在浏览器中查看，按 o 打开": "Press o to view this page in a browser",
    "网页预览失败，按 o 在浏览器打开": "Preview failed · o Open in browser",
    "没有可提取的静态正文，按 o 在浏览器打开": "No static text · o Open in browser",
    "子代理": "Subagents",
    "任务": "Task",
    "代理": "Agent",
    "状态": "Status",
    "用时": "Time",
    "已完成": "Done",
    "失败": "Failed",
    "已中断": "Stopped",
    "进行中": "Running",
    "等待审批": "Approval",
    "等待输入": "Input",
    "未知": "Unknown",
    "最新回复": "Last reply",
    "最近进展": "Latest update",
    "暂无公开消息": "No public updates yet",
    "已切换会话或该子代理已不可用。": "Session changed or agent unavailable.",
    "暂无子代理。可在主会话中请求委派任务。": "No subagents. Ask the main agent to delegate a task.",
    "无法确认当前会话，请在 Codex 使用 /subagents。": "Cannot identify session. Try /subagents in Codex.",
    "无法打开该会话 · Space 查看详情": "Cannot open chat · Space Preview",
    "子代理预览   /   ": "Preview   /   ",
    "不可用": "Unavailable",
    "子代理   /   当前会话": "Subagents   /   Current session",
    "已选": "Selected",
    "已打开": "Open",
    "Esc 返回    i 输入": "Esc Back    i Input",
    "↑↓ 选择   i 主输入   Alt+F 放大   q 收起": "↑↓ Select   i Input   Alt+F Zoom   q Hide",
    "j/k 滚动   i 主输入   H/L 标签   q 收起": "j/k Scroll   i Input   H/L Tabs   q Hide",
    "Enter 打开对话   Space 只读预览   Esc 返回": "Enter Chat   Space Preview   Esc Back",
    "Enter 打开对话   Esc 返回列表": "Enter Chat   Esc Back to list",
    "子代理   Alt+; a 列表   Alt+; 1 主输入   /exit 关闭": "Agent   Alt+; a List   Alt+; 1 Input   /exit Close",
    "无法确认当前 Codex 会话，请重新打开 yanzi": "Cannot identify session · reopen yanzi",
    "没有唯一匹配的本地会话": "No unique local session",
    "会话文件路径不匹配": "Session path mismatch",
    "会话文件 ID 不匹配": "Session ID mismatch",
    "当前会话还没有已完成的回答": "No completed reply yet",
    "临时预览目录需要仅本人可访问": "Preview directory must be private",
    "临时预览版本过多": "Too many preview versions",
    "SSH 无法调用客户端的 Markdown 阅读器，请在终端阅读": "SSH cannot start a local Markdown reader",
    "当前终端没有可用的桌面，请在终端阅读": "No desktop available · read in terminal",
    "无法调用桌面应用选择器": "Cannot start the application chooser",
    "缺少 GIO 支持，无法确认 Markdown 默认程序": "GIO unavailable · cannot check Markdown app",
    "无法调用默认程序 · 按 O 选择程序": "Cannot open default app · press O to choose",
    "会话已切换，请重试": "Session changed · retry",
    "yanzi · 无法读取或打开当前回答": "yanzi · Cannot read or open reply",
}


def tr(label):
    return EN.get(label, label) if os.getenv("YANZI_LANG") == "en" else label


def language(p):
    if p["language"] != "auto":
        return p["language"]
    locale = os.getenv("LC_ALL") or os.getenv("LC_MESSAGES") or os.getenv("LANG", "")
    return "zh" if locale.lower().startswith("zh") else "en"


def translator(lang):
    def translate(zh, en):
        return en if lang == "en" else zh
    return translate


# Only translate static tmux templates. Never interpolate user-provided text.
LABELS = {
    "返回会话列表": "Back to sessions",
    "确认目录": "Confirm directory",
    "选择会话": "Select session",
    "会话说明": "Sessions",
    "新建": "New",
    "退出": "Quit",
    "输入": "Input",
    "输出": "Output",
    "切换": "Cycle",
    "会话": "Sessions",
    "子代理": "Agents",
    "链接": "Links",
    "侧聊": "Chat",
    "设置": "Settings",
    "提示": "Hints",
    "帮助": "Help",
    "取消": "Cancel",
    "未绑定": "Unbound",
    "恢复预览": "Restore preview",
}


def localize(text, p):
    if language(p) == "en":
        for zh, en in LABELS.items():
            text = text.replace(zh, en)
    return text
