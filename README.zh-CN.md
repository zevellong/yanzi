<div align="right"><a href="README.md">English</a> | <strong>简体中文</strong></div>

<h1 align="center">🐦 Yanzi · 燕子</h1>

<p align="center"><strong>一款为 AI Agent CLI 设计的预览增强工具</strong><br>
用 Vim 的移动键和 Vimium 的链接提示，在终端里阅读回答、跳转链接、预览文件。</p>

<p align="center"><a href="#核心特性">核心特性</a> · <a href="#快速开始">快速开始</a> · <a href="#阅读与预览">阅读与预览</a> · <a href="docs/settings-reference.md">设置与键位</a> · <a href="#常见问题">常见问题</a></p>

照常在 Codex、Claude Code 或 agy 里提问。想对照回答看图时，按 <kbd>F6</kbd> 进入预览，左边读解释，右边看图。看完按 <kbd>i</kbd> 回到输入框，接着写刚才的草稿。

![在 Konsole 中，左边的 Codex 回答标出了五个链接，右边的 Side 正在预览风电和光伏曲线](docs/images/zh-hints.png)

*截图来自 Konsole，使用虚构项目和离线示例数据。图中已按下 `f`，接着按 `s` 就能看「网页报告」。字母随屏幕内容变化。*

## 核心特性

- **类 Vim / Vimium 操作**，用熟悉的方式阅读和浏览 Agent 的输出。
- **终端内预览**，在回答旁直接查看图片、文档和表格。
- **Vomnibar 式全局搜索**，在一个搜索框里查找当前窗口的预览标签和最近访问的文件与目录。
- **纯键盘与键鼠协作**，可以全程用键盘操作，也可以随时搭配鼠标。
- **统一会话入口**，在同一界面管理 Codex、Claude Code 和 agy 的会话。

## 快速开始

Yanzi 在同一页列出 Codex、Claude Code 和 agy 的会话。选中后才在独立 tmux 中启动对应的原生 CLI。原来的命令、登录方式和项目配置都能继续用。

### 1. 安装

在 Linux 上准备好 [uv](https://docs.astral.sh/uv/)、Git、tmux 和一个已登录的 Agent CLI。在 **tmux 外的普通终端** 运行：

```sh
uv tool install git+https://github.com/zevellong/yanzi.git
yanzi
```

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

- `←` / `→` 或 `h` / `l` 切换 Agent，`↑` / `↓` 或 `k` / `j` 选择会话。也能点标签、滚轮选行、单击会话打开。
- `Enter` 在原项目目录继续，`n` 在当前目录新建。用 `/` 搜索标题、目录或 ID，`Esc` 取消搜索，`r` 刷新，`q` 退出。
- 默认记住上一次启动的 Agent。只浏览列表再退出不会改变默认项。要固定 Agent，运行 `yanzi settings`，在「常规 → 默认 Agent」里选择并按 `s` 保存。

| 想做什么 | 运行 |
| --- | --- |
| 统一会话入口 | `yanzi` 或 `yanzi agents` |
| 用默认 Agent 在当前目录新建 | `yanzi new` |
| 直接回到指定 Codex 会话 | `yanzi resume 会话ID` |
| 原生 Codex 列表或 Command Center | `yanzi --codex` 或 `yanzi --codex agents` |
| 直接进入原生 Claude Code | `yanzi --claude` 或 `yanzi --claude --resume` |
| 直接进入 agy Agent View 或新建 | `yanzi --agy` 或 `yanzi --agy new` |
| 只在当前终端运行新 Codex 会话 | `yanzi --no-daemon new` |
| 调整偏好或快捷键 | `yanzi settings` 或 `yanzi keys` |

### 3. 试一次预览

在有文件的项目目录里运行 `yanzi new`。进入输入框后按 `F6` → `t`，选一个 Markdown 文件或一张图片，按 `Enter` 打开。按 `i` 回到输入框。

## 阅读与预览

**输入时照常使用 Codex。** `/status` 仍是命令，`f` 可以直接打字。`F6` 在输入和预览之间切换。以下是普通预览的默认键位，随时按 `?` 查找操作。

| 任务 | 按键 |
| --- | --- |
| 在输出和 Side 之间切换 | `Tab` 切换，`1` 回输出，`2`–`5` 直达前四个标签，`6` 查看更多 |
| 阅读长输出 | `j` / `k` 下移或上移，`d` / `u` 向下或向上翻半屏，`gg` / `G` 到开头或末尾 |
| 在回答中定位 | `[` / `]` 上一条或下一条回答，`{` / `}` 上一节或下一节，`#` 打开目录 |
| 搜索正文 | `/` 搜索，`n` / `N` 找下一处或上一处，`*` 搜索光标下的词 |
| 定位屏幕上的链接 | `f` 后输入标记字母打开，`yf` 复制目标，`gF` 多选本地文件后按 `Enter` |
| 搜索标签和最近访问（Vomnibar） | `T` 后输入关键词，`↑` / `↓` 选择，`Enter` 打开，`Esc` 取消 |
| 选中文字 | `v` 按字符选，`V` 按行选，`o` 换端点，`y` 复制，`gv` 恢复选区 |
| 对照文件 | `H` / `L` 切换相邻标签，`^` 回上个标签 |
| 管理预览 | `F` 切换全屏，`x` 关闭当前标签，`X` 恢复关闭的文件，`q` 收起 Side，`Q` 退出工作区 |
| 浏览目录 | `t` 打开目录，`h` 返回上级，`l` 进入，`.` 显示隐藏文件，`r` 刷新 |
| 用桌面程序查看 | 在 Side 按 `c` 复制路径，`o` 用默认应用打开，`O` 选择应用 |

**按错了就按 `Esc`。** 预览里先取消当前操作，再退出全屏或退回输出。要继续输入，按 `i` 或 `F6`。回到输入框后 `Esc` 由 Codex 处理，可能中断正在运行的任务。

### 找回刚才看过的图

上图中的 `power.png` 即使关了标签，也能按 `T`，输入 `pwr png` 找回来。文件名可以跳着打，多个关键词用空格隔开。遇到同名文件，再加一段父目录名。要在当前正文里找一句话，用 `/`。

### 找到上一次回答，接着问

![问答历史显示排版后的回答，底部保留原提问，右边仍然可以对照曲线](docs/images/zh-history.png)

在输出区按 `a` 打开最近完成的回答。再按一次 `a` 看列表，按 `/` 搜索。详情里用 `h` / `l` 切换问答，用 `j` / `k` 在内容块之间移动。

- **复制上一条完整回答**。从输入框按 `F6` → `1` → `a` → `y`，得到原始 Markdown，包含屏幕外的部分。
- **改一改再问**。在详情里按 `e` 复用提问，或按 `i` 写新草稿。`Ctrl+J` 换行，`Enter` 把草稿带回空的 Codex 输入框，由你确认发送。
- **回到阅读位置**。`q` 返回原处。`J` 尝试在原输出中定位当前内容，只有能唯一匹配时才跳转。

在 Linux 桌面上想用大窗口读长文，回到输出区按 `o`，用 Typora 打开最近完成的回答。按 `O` 可选择其他应用。Markdown 副本放在 `/tmp`，需要保留时请另存。

问答历史依赖本机能识别的 Codex 会话记录。用 SSH 时，这里的「本机」指运行 yanzi 的主机。

### 鼠标和键盘一起用

点正文、Side 或输入框切换焦点。滚轮作用于指针下的区域，可以一边在左边读，一边翻右边的报告。拖动选择文字，想精确调整选区再用 `v` 或 `V`。

在 Side 里拖选正文，松开鼠标就会请求复制。用 `v` 或 `V` 选好后按 `y` 复制。通过 SSH 连接时，远端只能确认选区已写入 tmux。如果本机粘贴不出文字，在 Tabby 里先按 `F` 放大 Side，再按住 `Shift` 拖选，用终端的复制命令复制。

Side 会在空闲时刷新当前文本文件。选取文字或输入搜索词时会暂停刷新。也可以退出选区后按 `r` 手动刷新。

看多页 PDF 或静态 HTML 时，分屏和全屏都能按 `Space` 翻到下一页，`Shift+Space` 回上一页。终端分不清两者时用 `←` / `→`。按 `p` 切换版面和正文，方便搜索、复制。

## 预览工具

| 文件 | 查看方式 |
| --- | --- |
| PNG、JPEG、WebP 等图片 | Chafa 配合 Sixel 显示图像。终端不支持时可用 Chafa 或 Pillow 显示字符图 |
| PDF | 使用 Poppler 的 `pdfinfo`、`pdftoppm` 和 `pdftotext` 分页查看或提取文字 |
| 本地 HTML | PySide6 的 Qt WebEngine 和 Qt PDF 用于静态版面预览。脚本和外部资源受限，交互页面请用浏览器打开 |
| Markdown、源码、JSON、CSV、TSV | 直接阅读和搜索，可继续打开能识别的本地路径。大文件的预览会截断 |
| 目录、ZIP | 浏览目录或查看压缩包条目 |
| DOCX、PPTX 等 | 在桌面环境用 `o` 或 `O` 交给外部应用 |

## 常见问题

**关掉终端，任务还在吗？**

默认连接 Codex 共享后台。关窗时 yanzi 清理自己的 tmux，后台正常运行时任务可以继续。重新运行 `yanzi` 选择原会话即可。希望关窗就中断新任务，用 `yanzi --no-daemon new` 或在设置里关闭「关窗后继续运行」。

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
