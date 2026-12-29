<div align="right"><a href="README.md">English</a> | <strong>简体中文</strong></div>

<h1 align="center">🐦 Yanzi · 燕子</h1>

<p align="center"><strong>一款为 AI Agent CLI 设计的预览增强工具</strong><br>
用 Vim 的移动键和 Vimium 的链接提示，在终端里阅读回答、跳转链接、预览文件。</p>

<p align="center"><a href="#核心特性">核心特性</a> · <a href="#快速开始">快速开始</a> · <a href="#阅读与预览">阅读与预览</a> · <a href="#同时使用多个-agent">多个 Agent</a> · <a href="#预览工具">预览工具</a> · <a href="#让-agent-主动预览">MCP</a> · <a href="docs/settings-reference.md">设置与键位</a> · <a href="#常见问题">常见问题</a></p>

在 Codex、Claude Code 或 agy 里照常提问。想核对回答时，按 <kbd>F6</kbd> 进入预览，按 <kbd>f</kbd> 选择链接。看完按 <kbd>i</kbd> 回到刚才的草稿。

![从 MCP 对照卡跳到源码，搜索并复制函数，放大图表、核对 CSV，切换 Agent 后接着写草稿](docs/images/zh-demo.gif)

[观看 1080p MP4](docs/images/zh-demo.mp4) · 18 秒 · 25 fps

*Konsole 实录。演示使用离线示例数据，脚本调用 Yanzi MCP，并模拟其他 Agent 窗口。*

## 核心特性

- **用 Vim / Vimium 的方式读长回答。** 全程用键盘翻页、跳链接、复制内容，也可以配合鼠标点击、滚动和拖选。
- **在终端里对照文件。** 在回答旁查看图表、PDF、HTML、表格和高亮的源码行，通过 SSH 也能用。
- **用 Vomnibar 式搜索找回预览。** 输入文件名片段或目录名，找回当前窗口的标签、最近看过的文件和目录。
- **从收藏的项目启动会话。** 不用先 `cd`，在统一入口选择 Codex、Claude Code 或 agy。每个 Agent 窗口独立保留预览。
- **让 Agent 主动展示结果。** 启用[可选 MCP 工具](#让-agent-主动预览)后，Agent 可以在右侧打开报告或放一张临时对照卡，左侧照常输入。

## 快速开始

Yanzi 在同一页列出 Codex、Claude Code 和 agy 的会话。选中后才在独立 tmux 中启动对应的原生 CLI。原来的命令、登录方式和项目配置都能继续用。

### 1. 安装

在 Linux 上准备好 [uv](https://docs.astral.sh/uv/)、Git、tmux 和一个已登录的 Agent CLI。在 **tmux 外的普通终端** 运行：

```sh
uv tool install git+https://github.com/zevellong/yanzi.git
yanzi doctor
yanzi
```

`yanzi doctor` 在本机检查 tmux、Agent CLI、会话索引和可选预览工具。脚本可用 `yanzi doctor --json`。界面默认跟随系统语言，也可在 `yanzi settings` 里指定中文或英语。

Yanzi 自动安装 Python 依赖，从 `PATH` 查找 `codex`、`claude` 或 `agy`。只需安装你要用的 CLI。若提示找不到 `yanzi`，运行 `uv tool update-shell` 后重开终端。

<details>
<summary>预览工具、更新、卸载与源码安装</summary>

- 需要 Python 3.11+（uv 可自动准备）和支持 `mouse_hyperlink`、`display-popup` 的 tmux。截图环境使用 Codex 0.180.0 和 tmux 3.8a。
- 建议安装 Chafa 和 Poppler。Arch Linux 可用 `sudo pacman -S tmux chafa poppler`，Debian / Ubuntu 可用 `sudo apt install tmux chafa poppler-utils`。详见[预览工具](#预览工具)。
- 需要 HTML 静态版面时，在安装命令的 `install` 后加 `--with PySide6`。默认按正文预览，避免下载整套 Qt。
- 已下载源码可在项目根目录运行 `uv tool install .`。更新 GitHub 版用 `uv tool upgrade yanzi`，卸载用 `uv tool uninstall yanzi`。
- Codex 默认使用共享后台。若不想连接后台，可用 `yanzi --no-daemon`。

</details>

### 2. 选择会话

![统一会话入口，顶部切换 Agent，下方按最近活动显示会话和项目](docs/images/zh-sessions.png)

*图中按 Agent 列出会话。开发版还可以从最左侧的「项目」标签进入收藏目录，直接新建或恢复会话。*

- `←` / `→` 或 `h` / `l` 切换 Agent，`↑` / `↓` 或 `k` / `j` 选择会话。也能点标签、滚轮选行、单击会话打开。
- 按 `s` 打开设置，保存后自动返回。金色表示等待审批或输入，青色表示进行中，红色表示失败，灰色表示已完成。
- Codex 的「最近一轮」每两秒刷新可见行，浏览时不会重新排序。状态来自本地分页历史，缺少记录时显示「未知」。等待审批或输入需要 Codex 明确记录。
- `Enter` 在原项目目录继续，`n` 选择新会话的工作目录。用 `/` 搜索标题、目录或 ID，`Esc` 取消搜索，`r` 刷新，`q` 退出。
- 默认记住上一次启动的 Agent。只浏览列表再退出不会改变默认项。要固定 Agent，运行 `yanzi settings`，在「常规 → 默认 Agent」里选择并按 `s` 保存。

| 想做什么 | 运行 |
| --- | --- |
| 统一会话入口 | `yanzi` 或 `yanzi agents` |
| 用默认 Agent 在当前目录新建 | `yanzi new` |
| 直接回到指定 Codex 会话 | `yanzi resume 会话ID` |
| 原生 Codex 列表或 Command Center | `yanzi --codex` 或 `yanzi --codex agents` |
| 新建或恢复 Claude Code 会话 | `yanzi --claude`、`yanzi --claude new` 或 `yanzi --claude --resume` |
| 直接进入 agy Agent View 或新建 | `yanzi --agy` 或 `yanzi --agy new` |
| 新建不连接共享后台的 Codex 会话 | `yanzi --no-daemon new` |
| 调整偏好或快捷键 | `yanzi settings` 或 `yanzi keys` |

**不用先 `cd`。** 切到最左侧「项目」标签，按 `b` 收藏已有项目或按 `a` 添加目录。用 `/` 搜索，`Enter` 查看该目录下所有 Agent 的历史，`n` 直接在该项目新建。

在 Agent 标签按 `n`，接着按 `Enter` 使用当前目录、`1–9` 选择收藏、`p` 输入路径并用 `Tab` 补全，或按 `t` 使用独立临时目录。临时会话不出现在 Yanzi 历史里，原生 CLI 仍可能记录。详见[项目与临时会话](docs/settings-reference.md#项目与临时会话)。

常用参数如 `yanzi --yolo` 仍可直接使用。遇到未识别的选项，Yanzi 会在启动后台前提示。用 `yanzi --codex ...` 直接传递其他 Codex 参数。

### 3. 试一次预览

在有文件的项目目录里运行 `yanzi new`。进入输入框后按 `F6` → `t`，选一个 Markdown 文件或一张图片，按 `Enter` 打开。按 `i` 回到输入框。

## 同时使用多个 Agent

按 `F6` 进入预览，再按大写 `A` 打开窗口管理器。按 `n` 直接选择新窗口的工作目录，左右切换 Agent，按 `r` 选择已有会话。例如，先开一个 agy，再选 Codex 恢复一个项目，接着新建另一个 Codex。每个窗口单独保留输入草稿、文件标签、目录、阅读位置和选区。

| 在哪里 | 操作 |
| --- | --- |
| 普通预览 | `<` / `>` 循环切换已打开的 Agent，`H` / `L` 切换当前 Side 标签，`i` 回到输入框 |
| 窗口管理器 | `1`–`9` 按编号切窗，`/` 搜索，`j` / `k` 或上下键选择，`Enter` 或单击切换，`Esc` 返回 |
| 窗口管理器 | `s` 回到会话列表，换掉当前窗口。目标已打开时只切换，保留两个窗口 |
| 窗口管理器 | `R` 查看整个工作区的重载计划，再按 `R` 确认。请先保存草稿，详情见[工作区快捷键](docs/settings-reference.md#工作区快捷键) |
| 窗口管理器 | `x` 关闭选中窗口，`d` 离开并保留全部窗口，`Q` 关闭全部。关闭前按 `y` 确认 |
| 会话选择器 | 左右选择 Agent，上下选择已有会话，回车继续，`n` 选择工作目录，默认使用发起窗口的目录 |

底栏的 `[2/4 · ⚠1]` 表示当前是第 2 个窗口，共 4 个，其他窗口中有 1 个在等待审批或输入。仅统计能从本地 Codex 记录确认的状态。Claude Code 和 agy 显示窗口是否打开。子代理和侧聊不占窗口编号。

![管理器列出四个窗口，金色表示另一个 Codex 正在等待审批](docs/images/zh-manager.png)

## 阅读与预览

**按键前看一眼底栏。** 深底金字的 `INSERT` 表示可以打字。`PREVIEW` 用主题色高亮当前的输出区或 Side。分屏时，活动边框也会从金色变为青色，隐藏快捷键提示后仍能辨认。

**输入时照常使用原生 CLI。** 例如在 Codex 里，`/status` 仍是命令，`f` 仍是普通字符。`F6` 在输入和预览之间切换。按 `?` 看常用操作，直接回车打开设置。按 `Tab` 切到按功能分组的全部快捷键，按 `/` 搜索。下表列出普通预览的默认键位。

| 任务 | 按键 |
| --- | --- |
| 在输出和 Side 之间切换 | `Tab` 切换，`1` 回输出，`2`–`5` 直达前四个标签，`6` 查看更多 |
| 阅读长输出 | `j` / `k` 下移或上移，`d` / `u` 向下或向上翻半屏，`gg` / `G` 到开头或末尾 |
| 跳到回答开头 | 在 Codex 输出区，`[` 跳到上一条。若本条开头已滚出屏幕，先回到本条开头。`]` 跳到下一条。尽量从提问开始显示，最多留 3 行。长提问或工具进度只留 2 行，`z[` / `z]` 居中 |
| 在回答中定位 | `{` / `}` 上一节或下一节，`#` 打开目录 |
| 搜索正文 | `/` 搜索，`n` / `N` 找下一处或上一处，`*` 搜索光标下的词 |
| 定位屏幕上的链接 | `f` 后输入标记字母打开，`yf` 复制目标，`gF` 多选本地文件后按 `Enter` |
| 搜索标签和最近访问（Vomnibar） | `T` 后输入关键词，`↑` / `↓` 选择，`Enter` 打开，`Esc` 取消 |
| 选中文字 | `v` 按字符选，`V` 按行选，`o` 换端点，`y` 复制，`gv` 恢复选区 |
| 对照文件 | `H` / `L` 切换相邻标签，`^` 回上个标签 |
| 管理预览 | `F` 切换全屏，`x` 关闭当前标签，`X` 恢复关闭的文件，`q` 收起 Side，`Q` 单窗退出、多窗打开退出菜单 |
| 浏览目录 | `t` 打开目录，`h` 返回上级，`l` 进入，`.` 显示隐藏文件，`r` 刷新 |
| 用桌面程序查看 | 在 Side 按 `c` 复制路径，`o` 用默认应用打开，`O` 选择应用 |

**按错了就按 `Esc`。** 预览里先取消当前操作，再退出全屏或退回输出。要继续输入，按 `i` 或 `F6`。回到输入框后 `Esc` 由原生 CLI 处理，可能中断正在运行的任务。

**等回答时可以继续看 Side。** 从底部进入预览后，Yanzi 约每 2 秒检查本机 Codex 分页会话的状态。完成、失败、中断或等待你处理时，当前窗口会尝试刷新输出，保留 Side 焦点。后台窗口切回后再刷新。上翻、搜索或选中文字时会保留阅读位置。在输出区按 `G` 查看最新内容，按 `i` 返回输入框。输入时看到 `New activity`，单击提示或按 `Ctrl+End` 即可回到底部。

### 找回刚才看过的图

比如刚看过 `power.png`，关掉标签后按 `T`，输入 `pwr png` 就能找回来。文件名可以跳着打，多个关键词用空格隔开。遇到同名文件，再加一段父目录名。要在当前正文里找一句话，用 `/`。

### 找到上一次回答，接着问

![问答历史显示排版后的回答，底部保留原提问，右边仍然可以对照曲线](docs/images/zh-history.png)

在输出区按 `a` 打开最近完成的回答。再按一次 `a` 看列表，按 `/` 搜索。详情里用 `h` / `l` 切换问答，用 `j` / `k` 在内容块之间移动。

- **复制上一条完整回答**。从输入框按 `F6` → `1` → `a` → `y`，得到原始 Markdown，包含屏幕外的部分。
- **改一改再问**。在详情里按 `e` 复用提问，或按 `i` 写新草稿。`Ctrl+J` 换行，`Enter` 把草稿带回空的 Codex 输入框，由你确认发送。
- **回到阅读位置**。`q` 返回原处。`J` 尝试在原输出中定位当前内容，只有能唯一匹配时才跳转。

在 Linux 桌面上想用大窗口读长文，回到输出区按 `o`，用系统默认的 Markdown 应用打开最近完成的回答。按 `O` 可选择其他应用。Markdown 副本放在 `/tmp`，需要保留时请另存。

问答历史依赖本机能识别的 Codex 会话记录。用 SSH 时，这里的「本机」指运行 yanzi 的主机。

### 鼠标和键盘一起用

点正文、Side 或输入框切换焦点。滚轮作用于指针下的区域，可以一边在左边读，一边翻右边的报告。拖动选择文字，想精确调整选区再用 `v` 或 `V`。

在 Codex 默认键位下，`/btw` 和 `/side` 会暂时收起文件预览。单击侧聊里的图片链接或文件路径，右侧会切回预览并保留原有标签。想继续侧聊，回到输入区按 `Ctrl+X`，松开后按 `s`。

在 Side 里拖选正文，松开鼠标就会请求复制。用 `v` 或 `V` 选好后按 `y` 复制。通过 SSH 连接时，远端只能确认选区已写入 tmux。如果本机粘贴不出文字，在 Tabby 里先按 `F` 放大 Side，再按住 `Shift` 拖选，用终端的复制命令复制。

Side 会在空闲时刷新当前文本文件。选取文字或输入搜索词时会暂停刷新。也可以退出选区后按 `r` 手动刷新。

看多页 PDF 或静态 HTML 时，分屏和全屏都能按 `Space` 翻到下一页，`Shift+Space` 回上一页。未放大时也可用 `←` / `→`。按 `p` 切换版面和正文，方便搜索、复制。

**看清小字。** 在图片、PDF 或 HTML 版面里，按 `+` / `-` 调整倍率，放大后用 `h j k l` 或方向键平移，`0` 或 `Esc` 恢复整页。PDF 默认裁掉白边，按 `M` 对照原页。放大后仍可用空格翻页。

在 SSH 上看图卡顿时，按 `R` 切到 Fast。在 Output 或 Side 选中文字，或在图片上按 `v` 拖框，再按 `e` 准备提问，由你确认发送。按 `B` 查看本地 Codex 最近一轮记录。详见[画质、引用与审阅](docs/settings-reference.md#画质与远程预览)。

![预览代码时定位并高亮 forecast.py 第 142 行](docs/images/zh-code.png)

<details>
<summary>查看同一回答里的 CSV 表格与图片预览示例</summary>

![逐站数据对齐显示，底部显示已展示的列数和总列数](docs/images/zh-table.png)

![用链接提示打开图表，同时对照左侧回答](docs/images/zh-hints.png)

</details>

## 预览工具

| 文件 | 查看方式 |
| --- | --- |
| PNG、JPEG、WebP 等图片 | 本机 Konsole 26.12.0 及以上版本优先用 Kitty 图形协议。其他环境沿用 Chafa Sixel 或字符预览 |
| PDF | 使用 Poppler 的 `pdfinfo`、`pdftoppm` 和 `pdftotext` 分页查看或提取文字 |
| 本地 HTML | PySide6 的 Qt WebEngine 和 Qt PDF 用于静态版面预览，按窗格比例调整页面。脚本和外部资源受限，交互页面请用浏览器打开 |
| Markdown 和文本 | 阅读、搜索和跟随本地链接。大文件仅显示前 160,000 字节 |
| 源码和配置 | 常见语言支持语法高亮，窗格宽度达到 36 列时显示行号。点击 `auth.py:142` 或用 `f` 打开 `auth.py#L142`，显示行号并高亮目标行。长文件和压缩代码回退到纯文本 |
| CSV、TSV | 优先显示对齐的表格，最多预览 500 条记录（含首行），窄屏下 `3/6` 表示已显示 6 列中的前 3 列，可按 `F` 全屏。按 `p` 切换原文，带行号的链接直接打开原文 |
| 目录、ZIP | 浏览目录或查看压缩包条目 |
| DOCX、PPTX 等 | 在桌面环境用 `o` 或 `O` 交给外部应用 |

本机不需要安装 Kitty 终端。SSH 和 Web 不自动启用 Kitty 协议。已确认客户端兼容时可用 `YANZI_IMAGE=kitty yanzi` 试用，显示异常时用 `YANZI_IMAGE=sixel yanzi` 或 `YANZI_IMAGE=symbols yanzi` 启动。

## 让 Agent 主动预览

启用可选的 MCP 后，Agent 可以在右侧展示图表、高亮源码行，或用 `yanzi_note` 放一张临时对照卡。输入焦点留在左侧。

用下面的命令试一次 Codex，不改全局配置。进入后输入 `/mcp` 查看是否有 4 个工具。

```sh
yanzi --codex --no-daemon new \
  -c 'mcp_servers.yanzi={command="yanzi",args=["mcp"],env_vars=["YANZI_SOCKET","TMUX_PANE"]}'
```

试着说“把刚才两个方案做成临时对照卡放在右边，附上原设计链接”。[查看 Claude Code 和 agy 配置、可选 Skill 与排障说明](docs/settings-reference.md#mcp)。

## 常见问题

**关掉终端，任务还在吗？**

| 场景 | 关终端或 SSH 断线 | 预览按 `Q` | Agent 内正常退出 |
| --- | --- | --- | --- |
| 普通单窗 | 清理工作区，Codex 后台任务可能继续 | 立即退出 | 关闭工作区 |
| 单窗 Codex 加 `--no-daemon`，未留驻 | 前台任务可能中断 | 立即退出 | 关闭工作区 |
| 两个及以上窗口 | 自动留驻 | 回车或 `d` 留驻，`x` 关当前，`Q` 关全部 | 只关当前窗口 |
| 已留驻的单窗 | 继续留驻 | 立即退出 | 关闭工作区 |

单窗按 `F6` → `A` → `d` 可主动留驻，多窗减到一窗也保留此状态。`--no-daemon` 只控制 Codex 共享后台。多窗菜单里关窗口需按 `y` 确认，可能中断前台任务，历史记录保留。

在同一主机用同一用户运行 `yanzi`，从列表顶部接回仍在运行的工作区。一次只能连接一个客户端。用 `yanzi doctor` 查看工作区，`yanzi doctor --clean` 只清理已确认失联的工作区。

**SSH 下怎样在眼前这台电脑打开网页？**

在 Tabby 里先试 `Shift` + 单击网址。文件预览仍由远端完成，桌面打开操作受限。网络延迟高时，`Shift` + 拖动可用 Tabby 本地选区。需要更多客户端操作可看[可选的 Tabby 插件](tabby-yanzi-links/README.md)。Windows 客户端尚未实机验证。

**能在浏览器里用吗？**

安装 ttyd 后运行 `yanzi --web --no-open`，按终端打印的步骤建立 SSH 隧道，在本机浏览器打开地址。浏览器显示同一套终端界面。当前连接结束后需重新启动入口。

**能换语言、改键、隐藏提示吗？**

预览里按 `?` 选择「设置」，或运行 `yanzi settings`。只想临时隐藏底栏，在 `?` 里选「提示栏开关」。详见[设置与键位参考](docs/settings-reference.md)。

**怎样查看子代理？**

在支持的 Codex 会话里按 `?`，选择「子代理列表」查看进展。要打开 Codex 自带的侧聊，选「原生侧聊」。文件预览仍由 Side 管理。

**不同 CLI 的功能相同吗？**

三者共用会话入口、终端阅读、链接提示和 Side 文件预览。问答历史、章节跳转、原生侧聊和子代理操作依赖 Codex。启动页只读本地会话索引和记录，列表缺项时可以用各 CLI 的原生选择器。直接传入的 Codex 参数（如 `yanzi --yolo`）仍交给 Codex，权限参数不会传给其他 Agent。

---

[MIT 许可证](LICENSE) · [使用设置](docs/settings-reference.md) · 文档编排参考 [Mux0](https://github.com/10xChengTu/Mux0)
