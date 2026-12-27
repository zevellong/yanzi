<div align="right"><a href="settings-reference.en.md">English</a> | <strong>简体中文</strong></div>

# Yanzi 设置与键位

[返回首页](../README.zh-CN.md) · [常用设置](#常用设置) · [配置文件](#配置文件) · [自定义快捷键](#自定义快捷键)

在预览里按 `?`，选择「设置」。也可以从 shell 运行 `yanzi settings`，或用 `yanzi keys` 直接查看生效键位。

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

从会话内保存时，多数设置应用到当前窗口和以后打开的窗口。其他已打开的窗口保持原样。「关窗后继续运行」和「Codex 滚轮倍率」在下次启动时生效。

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
| 语言 | `language` | `"zh"` | `"en"` 为英语。`"auto"` 根据语言环境选择中文或英语 |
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
