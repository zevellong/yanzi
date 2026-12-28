<div align="right"><a href="settings-reference.en.md">English</a> | <strong>简体中文</strong></div>

# Yanzi 设置与键位

[返回首页](../README.zh-CN.md) · [常用设置](#常用设置) · [配置文件](#配置文件) · [自定义快捷键](#自定义快捷键) · [工作区快捷键](#工作区快捷键) · [项目与临时会话](#项目与临时会话) · [MCP](#mcp)

在预览里按 `?`，再按 `Enter` 打开设置。「常用」页根据当前焦点和文件类型显示操作。「全部」页按功能分组，显示生效的自定义键位。`—` 表示未绑定快捷键，仍可选中执行。灰色操作在当前区域不可用。

- `Tab` 或 `1` / `2` 切换「常用」和「全部」。双栏时用 `h` / `l` 或左右键换栏，单栏时左右键切页。
- `j` / `k`、上下键或滚轮选择，`Enter` 或单击执行。长列表用 `Space` / `u` 或 `PgDn` / `PgUp` 翻页。
- `/` 搜索两页的操作名、按键或动作 ID。`Esc` 先退出搜索，再关闭帮助。

也可以从 shell 运行 `yanzi settings`，或用 `yanzi keys` 直接查看生效键位。

![设置中心的常规页面，左列为设置分类，右列显示语言、配色、提示栏和滚轮倍率](images/zh-settings.png)

## 常用设置

| 想调整的行为 | 操作 |
| --- | --- |
| 临时收起底部提示 | 预览里按 `?`，选「提示栏开关」。下次启动仍按保存值显示 |
| 每次启动都收起 | 「常规」→「常驻提示栏」关闭，按 `s` |
| 调快 Codex 滚轮 | 「常规」→「Codex 滚轮倍率」输入 `5`，保存后重新启动。输入 `0` 恢复跟随 Codex |
| 每次进入预览都先读输出 | 「模式与焦点」→ 关闭「再次进入时恢复焦点」 |
| 让 `6j` 下移六行 | 「模式与焦点」→ 开启「普通模式数字前缀」。之后用 `Tab` 切区，`gt` / `gT` 切标签 |
| 检查 Shift+空格为何没反应 | 「高级」→「测试终端键码」。若与空格相同，用 `h` 或 `←` 向前翻页 |

从章节目录按 `J` 远距离跳转后，等目标位置稳定再输入 `12j` 这样的连续按键。测试中紧接着输入偶尔没有到达预期行。

**编辑设置**时，用 `Tab` 选择模块，`j` / `k` 或方向键选行，`←` / `→` 切换选项，`Enter` 编辑，`/` 搜索。`Esc` 取消当前步骤，`s` 保存，`q` 放弃未保存的修改。

从会话内保存时，多数设置会更新当前工作区的所有窗口和以后的新窗口。其他已打开的工作区保持原样。「关窗后继续运行」和「Codex 滚轮倍率」在下次启动时生效。

## 配置文件

默认目录为 `~/.config/yanzi/`。设置了 `XDG_CONFIG_HOME` 时使用 `$XDG_CONFIG_HOME/yanzi/`。偏好保存在 `settings.toml`，快捷键保存在 `keymap.toml`。没有 TOML 偏好文件时仍能读取旧的 `settings.json`。手动修改后，新开窗口检查结果。

例如，下面这份 `settings.toml` 使用系统语言、鼠尾草绿配色和五倍滚轮速度，默认先读 PDF 文字。

```toml
language = "auto"
theme = "sage"
hints = true
codex_speed = 5
pdf_text = true
```

### 常规、模式与焦点

| 界面 | 配置项 | 默认值 | 作用 |
| --- | --- | --- | --- |
| 语言 | `language` | `"auto"` | `"en"` 为英语。`"auto"` 根据语言环境选择中文或英语 |
| 预览配色 | `theme` | `"mist"` | 雾蓝、鼠尾草绿 `"sage"`、暖杏 `"apricot"`、经典深蓝 `"classic"` |
| 默认 Agent | `default_agent` | `"last"` | 启动页和 `yanzi new` 跟随上次启动，也可固定为 `"codex"`、`"claude"` 或 `"agy"`。下次启动生效 |
| 常驻提示栏 | `hints` | `true` | 新窗口显示底部快捷键 |
| 关窗后继续运行 | `background` | `true` | 使用共享 Codex 后台。`--no-daemon` 可为本次关闭 |
| Codex 滚轮倍率 | `codex_speed` | 省略 | 范围 `0.1`–`20`。还原时删除此行。仅传给 Codex，终端设置保持原样 |
| 再次进入时恢复焦点 | `remember_focus` | `true` | 第一次进入聚焦输出，以后记住阅读区域 |
| 普通模式数字前缀 | `count_prefix` | `false` | 启用后以 `1`–`99` 重复支持的移动，替代数字定位。选区模式始终支持计数 |

### Side、文件浏览器、鼠标和文件规则

| 界面 | 配置项 | 默认值 | 作用 |
| --- | --- | --- | --- |
| Side 宽度 | `side_width` | `40` | 首次打开占窗口宽度的百分比，整数 `20`–`75` |
| 文件名自然排序 | `natural` | `true` | 让 `fig2` 排在 `fig10` 前面 |
| 显示隐藏文件 | `hidden` | `false` | 在目录中按 `.` 可临时切换 |
| 全屏多页版面鼠标翻页 | `mouse_pages` | `true` | 作用于全屏多页文档的页面区域。客户端可能截获右键 |
| HTML 默认正文 | `html_text` | `false` | 开启后先读文字。`p` 切换当前文档的显示方式 |
| PDF 默认正文 | `pdf_text` | `false` | 开启后优先使用提取的文字。扫描件可能没有文字层 |
| 本机终端浏览器 | `terminal_browser` | `[]` | 本机可填 `["w3m"]` 等已安装命令及参数，网址会追加在末尾。SSH 下由客户端处理 |

## 自定义快捷键

在设置里按 `/` 搜索动作名，按 `Enter` 更改。一个动作可以绑定多个按键。用 `←` / `→` 选中绑定，`a` 增加，`d` 删除，`r` 恢复该项。按 `?` 查看生效键位。「高级」中可以检查冲突或恢复默认键位。

默认只有 `F6` 用来全局切换模式，Leader 前缀关闭。下面的 `keymap.toml` 示例把进入输入和预览分开，在预览里增加 `;c` 打开设置、`;b` 临时切换提示栏，并把 `H` / `L` 改为 Side 阅读历史的后退与前进。仍可用 `gT` / `gt` 切换标签。输入框里分号照常输入。

```toml
[global]
F2 = "mode.insert"
F6 = "mode.preview"

[leader]
key = ";"

[leader.bindings]
c = "settings.open"
b = "hints.toggle"

[preview]
H = "jump.back"
L = "jump.forward"
```

| 作用域 | 生效范围 |
| --- | --- |
| `[global]` | 整组替换模式键。选用 `F1`–`F12`。默认是 `F6 = "mode.toggle"` |
| `[preview]` | 普通预览。未列出的键保留默认，值写 `""` 移除绑定 |
| `[preview.paged]` | 分页文档的上、下一页 |
| `[preview.paged.fullscreen]` | 仅全屏分页时覆盖翻页键 |
| `[browser]` / `[visual]` | 分别用于目录和选区操作 |
| `[leader]` / `[leader.bindings]` | 预览前缀和后续动作 |

启动时如果键位文件校验失败，程序提示错误并退回默认键位。可从 `yanzi keys` 对照实际结果。

## 工作区快捷键

默认预览键位为 `A`（`workspace.manage`）、`<`（`workspace.previous`）、`>`（`workspace.next`）和 `Q`（`workspace.quit`）。在设置中修改预览键位即可。输入区仍由 Agent CLI 控制。

`background` 控制 Codex 共享后台。工作区留驻由第二个窗口成功打开或管理器中的 `d` 触发。两者独立。每个窗口单独保存 Side 状态，主题和键位在工作区内共享。

管理器里按 `1`–`9` 切换到对应编号，搜索时数字正常输入。图片与文档版面的 `+`、`-` 和 PDF 的 `M` 分别对应 `view.zoom_in`、`view.zoom_out`、`view.trim`。放大时移动键用于平移，行首键（默认 `0`）复位。

## 项目与临时会话

在启动页用 `h` / `l`、左右键或鼠标切换标签。「项目」按完整工作目录合并本地历史，不合并同名目录或子目录。收藏在前，其余按最近活动排序。最近一轮状态只取该项目最新会话可核实的 Codex 记录。

- `b` 收藏或取消，`a` 直接添加目录。取消收藏不会删除会话或文件。`/` 搜索项目名或路径，`Enter` 查看项目内的全部会话，`Esc` 返回项目列表。
- 项目页或项目内按 `n` 就地新建。优先使用项目默认 Agent，其次用最近一个会话的 Agent，最后使用启动页默认 Agent。只保存目录和 Agent，不自动开启 `--yolo`。
- 在 Agent 标签按 `n` 时保留当前 Agent。`Enter` 或 `.` 使用当前目录，`1–9` 直达前九个收藏，更多收藏用上下键选择。`F6` → `A` → `n` 使用相同面板，左右选择 Agent，`r` 打开历史列表。
- `p` 输入路径，支持 `~/`、绝对和相对路径。空格无需转义。`Tab` 优先匹配当前层的目录前缀，也可模糊匹配。多项时用上下键选择，`Tab` 继续深入，`Enter` 使用。`Ctrl+U` 清空。新目录需按 `y` 确认创建。`Esc` 逐级返回。
- `t` 在 `$XDG_STATE_HOME/yanzi/scratch/`（默认 `~/.local/state/yanzi/scratch/`）下创建独立目录。该目录的会话从 Yanzi 历史和项目列表中隐藏。断线留驻时照常接回，工作区结束时仅清理空目录。生成的文件会保留。原生 Agent 仍可能保存会话、日志和历史。

收藏按顺序保存在 `~/.config/yanzi/projects.toml`（遵循 `XDG_CONFIG_HOME`）。可选的 `name` 设置短名，`agent` 可填 `codex`、`claude` 或 `agy`。编辑后在项目页按 `r` 刷新。

```toml
[[projects]]
path = "~/Projects/weather"
name = "Weather"
agent = "codex"
```

## MCP

### 先用 Codex 试一次

在项目目录运行下面的命令，不改全局配置。进入 Codex 后输入 `/mcp`，检查是否显示 `yanzi: connected (4 tools)`。

```sh
yanzi --codex --no-daemon new \
  -c 'mcp_servers.yanzi={command="yanzi",args=["mcp"],env_vars=["YANZI_SOCKET","TMUX_PANE"]}'
```

### 四句话体验四个工具

文件名和页码可换成自己的。看代码时也可以说“在右边高亮 `src/auth.py` 第 142 行”。空项目也可以直接试第二句。

1. “把 `report.pdf` 第 3 页放在右边。”
2. “把固定间隔重试和指数退避做成临时对照卡放在右边。如果有原设计和相关代码，请附上文档链接和行号。”
3. “帮我排查右边选中的这段报错。” 先在 Side 用 `v` 选中，再按 `i` 回到输入框提问。
4. “看看当前工作区还开着哪些 Agent 窗口。”

### 配置 Agent

**Codex** 可将以下内容合入 `~/.codex/config.toml`，再运行 `yanzi --codex --no-daemon new`。

```toml
[mcp_servers.yanzi]
command = "yanzi"
args = ["mcp"]
env_vars = ["YANZI_SOCKET", "TMUX_PANE"]
```

**Claude Code 和 agy** 各用一条注册命令。在项目目录的 shell 中执行对应的一条，再从 Yanzi 打开该 Agent。MCP 进程需要继承 `YANZI_SOCKET` 和 `TMUX_PANE`，请勿把某个窗口的值写死在配置里。

```sh
claude mcp add yanzi -- yanzi mcp
agy mcp add yanzi yanzi mcp
```

[Claude Code MCP](https://code.claude.com/docs/en/mcp) · [Antigravity CLI MCP](https://antigravity.google/docs/build-mcp-servers/)

### 工具与临时对照卡

| 工具 | 行为 |
| --- | --- |
| `yanzi_preview` | 只预览当前工作目录内可读的本地文件。可指定从 1 开始的 `line`、`page` 或 `view` 为 `table` / `text`。不切焦点，不打开外部程序。返回 accepted 表示 Side 已接收，渲染可能还在进行。 |
| `yanzi_note` | 把对照卡放在当前 Side，保留左侧输入焦点。传入 `title`、`content` 和可选的 `format`（默认 `md`）。 |
| `yanzi_context` | 返回本窗口 Side 可见状态、最多 6 个项目内标签及可用的行号或页码。需要时可显式请求选区文本。 |
| `yanzi_windows` | 只列本工作区的窗口序号、Agent 类型、项目目录名和已知状态，不返回对话。 |

`count` 统计已打开的项目文件标签总数，`tabs` 最多列出 6 个。临时卡片单独列在 `notes` 中，`note` 表示当前可见卡片的标题。只打开一张临时卡时，`visible: true` 和 `count: 0` 可以同时出现。

**临时对照卡**带有 ✦ 标记。进入预览后按 `T` 搜标题、`临时` 或 `note`。按 `f` 或单击跳到原文，按 `^` 回到卡片。按 `1` 回到输出，按 `i` 继续输入。相对链接以创建卡片时的项目目录为基准。

```json
{"title":"方案对照","content":"[原设计](docs/design.md#L40) 与 `src/auth.py:142`"}
```

标题最多 40 字符，正文最多 64 KiB（UTF-8）。支持 Markdown、纯文本、diff、CSV、TSV、JSON 和常用源码格式，禁用 HTML 和 SVG。同一线程内同名更新。每个窗口的所有线程合计最多 8 张，按 `x` 关闭可腾出名额。

### 30 秒排障

| 现象 | 先检查什么 |
| --- | --- |
| 不确定是否已连接 | 在 Codex 或 [Claude Code](https://code.claude.com/docs/en/mcp) 中运行 `/mcp`，查看 Yanzi 的工具列表。本版提供 4 个工具。若只有 3 个，检查安装版本是否包含 `yanzi_note`，更新后重启 Agent。 |
| 找不到命令 | 在终端执行 `command -v yanzi`。若客户端的 `PATH` 缺少 `~/.local/bin`，把 MCP 启动命令换成查到的绝对路径。 |
| `no_active_window` | 确认从 Yanzi 内启动了 Agent 并切到对应窗口。刚执行 `/new` 时先发第一条消息。若使用 Codex 共享后台，按上面的配置试用 `yanzi --codex --no-daemon new`。 |
| `busy` | 结束正在进行的搜索、选区或侧聊，按 `i` 回到输入区再提问。 |
| `note_limit` | 按 `x` 关闭一张卡片，或在同一线程用原来的标题更新。 |

工具返回 `unavailable: true` 时，先看 `reason`。遇到 `not_found` 或 `invalid_arguments` 可核对路径或参数后更正一次。遇到 `busy`、`note_limit`、`outside_project`、`no_active_window` 或 `unavailable` 时不自动重试，直接在回复中保留链接或对比内容。

**Codex 共享后台**可能不传窗口标识。默认拒绝无法确认来源的请求。若接受按目录匹配的风险，可设置 `args = ["mcp", "--project-fallback"]`。缺少身份时，仅当已连接工作区中同目录只有一个窗口且它是当前本地 Codex 窗口时，才可展示文件或卡片。此时无法读取上下文或窗口列表。多开同一项目时建议使用直连配置。

直连且未绑定固定线程时，同一窗格里的 `/new` 和 `/resume` 会切换到对应线程的 Side 标签。设置了 `CODEX_THREAD_ID` 或启用了 `--project-fallback` 的连接仍固定在原线程。

### 安全与隐私

- Yanzi MCP 通过本机标准输入输出和工作区私有套接字通信，不监听网络端口。工具返回的信息会交给发起请求的 Agent。
- `yanzi_preview` 只读当前项目目录内的文件，拒绝越界路径和指向目录外的软链接。MCP 工具不能启动桌面程序或执行任意命令。
- 只有 `include_selection=true` 才会返回选区，最多 2,048 字符。用 `v` 或 `V` 选中再按 `i` 后，同一视图最多保留 90 秒选区位置。临时卡片只留在 Side 内存中，关闭即移除，暂时离开工作区时仍保留。

### 可选展示规则

安装包自带 [SKILL.md](../skills/yanzi-preview/SKILL.md)。`yanzi mcp --skill` 只将内容输出到终端。按下表选择保存位置。

| Agent | 默认用户级技能文件 |
| --- | --- |
| Codex | `~/.codex/skills/yanzi-preview/SKILL.md` |
| [Claude Code](https://code.claude.com/docs/en/skills) | `~/.claude/skills/yanzi-preview/SKILL.md` |
| [agy](https://antigravity.google/docs/skills/) | `~/.gemini/config/skills/yanzi-preview/SKILL.md` |

以下示例默认安装到 Codex。使用 Claude Code 或 agy 时，把第一行的目录改为 `$HOME/.claude/skills` 或 `$HOME/.gemini/config/skills`。已有同名技能目录时命令会停止。

```sh
skills_dir="${CODEX_HOME:-$HOME/.codex}/skills"
mkdir -p "$skills_dir" &&
  mkdir "$skills_dir/yanzi-preview" &&
  yanzi mcp --skill > "$skills_dir/yanzi-preview/SKILL.md"
```

规则建议通常展示一个成品，最多三个，重点放在最后。技能只指导 Agent 何时调用，不自动授予权限。

### 关闭 MCP 或停用 Skill

单次试用随本次 Codex 进程退出而结束。长期配置只需撤销自己添加的那一项，再重启 Agent。

| Agent | 撤销方式 |
| --- | --- |
| Codex | 从 `~/.codex/config.toml` 删除 `[mcp_servers.yanzi]` 配置块。 |
| Claude Code | 在注册时的项目目录运行 `claude mcp remove yanzi`。 |
| agy | 运行 `agy mcp remove yanzi`。 |

只想停用 Skill 时，把「可选展示规则」中对应的 `yanzi-preview` 目录移出技能目录即可，MCP 工具仍可使用。
