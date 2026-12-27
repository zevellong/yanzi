# Tabby：在发起 SSH 的电脑上打开网页

安装在 **运行 Tabby 的电脑**，不是 SSH 服务器。插件接管 Tabby 内置 SSH 标签中全屏终端应用的 HTTP(S) 左键单击，也处理 yanzi 的黄色网页字母标记。它不读取或写入剪贴板。文件、非链接区域、右键、Shift 选择仍按原来的方式处理。

1.2.1 优先响应网页单击，避免连点变成选词。手动 ssh 的本地标签须保留 yanzi 底栏。推荐使用 Tabby 内置 SSH。

## Side 翻页

1.3.0 在底部显示 `PREVIEW · SIDE  Space/Shift+Space` 时，把实体键盘的 Shift+空格传给 Side 作为上一页。普通空格下一页。分屏、全屏和目录内的多页临时预览均适用。需要保留快捷键提示，提示被隐藏或截断时请用 `h` 或 `←` 在文档中向前翻页。输入法占用组合键时，键盘事件可能不会到达 Tabby。

## Windows 安装

使用旧版客户端插件时，先从插件目录移出旧包，避免同时拦截鼠标或键盘事件。

1. 从服务器取回 `dist/tabby-yanzi-links-1.3.0.zip`。在 Tabby 的 Settings → Plugins 中打开插件目录。通常是 `%APPDATA%\tabby\plugins`。
2. 把压缩包里的整个 `tabby-yanzi-links` 文件夹解压到插件目录的 `node_modules` 下。若目录不存在则创建。确认 `node_modules\tabby-yanzi-links\package.json`、`index.js`、`links.js`、`selection.js` 在同一层，不要重复套目录。无需 npm、管理员权限或修改 SSH 配置。
3. 完全退出并重开 Tabby，通过内置 SSH 配置登录，启动新的 `yanzi`。**普通左键单击**网页标题或网址。不要用右键，Windows Tabby 在无选区时可能将右键或 Ctrl+左键解释为粘贴。
4. 在 Yanzi 按 `F6` 进入 Preview，再按小写 `f`。等出现 `yanzi F · [f]` 后，键入 Output 或 Side 网页旁的黄色字母；长编号可用退格撤回前缀。方括号内是实际触发键。大写 `F`（`Shift+f`）切换全屏。网页应只在 Windows 默认浏览器打开一次，草稿和已有预览不变，普通文件仍在右栏打开。按 `F6` 回到输入。

若更改了链接快捷键，插件支持 `yanzi F · [f]` 等提示中的单个字母或功能键。菜单、组合键等入口未收到对应的本地按键时，仍可单击网页标记。

卸载时退出 Tabby，把这个插件文件夹移出 `node_modules`，再启动 Tabby 即可。

## SSH 鼠标选取

标准包保留 Codex 原生拖选。按住 Shift 再用左键拖动，可直接使用 Tabby 本地选区，无需插件。这个方式适合 SSH 延迟较高时复制屏幕文字。复制到剪贴板的行为跟随 Tabby 的“选中即复制”设置。

可选的 `tabby-yanzi-links-1.3.0-local.zip` 把同一个插件的 `package.json` 中 `localSelection` 设为 true。两包只装一个。开启后，普通 Preview 的 Output 正文默认用 Tabby 本地选区，单击松手且内容未变时才传递点击。网页链接由插件优先接管，直接拖动网址会取消打开。按住 Shift 拖动可选取链接文字。Esc 清除本地选区。该选区只存在于 Tabby，无需在远端按 y。分屏时跨行选区可能包含右栏文字，此时可先放大 Output。

仅当 Tabby 内置 SSH 使用兼容的 xterm 前端，底部能识别 `yanzi PREVIEW · OUTPUT` 和 Codex 普通阅读提示时才启用。隐藏提示栏、输入、v/V、历史弹窗、Side 和其他终端程序继续使用原行为。需要恢复标准行为时关闭 Tabby，改回 false 并重启。Linux Tabby 内置 SSH 已通过本地临时 SSH 连接实测，Windows 尚未实测。

## 范围和验证

- 只响应客户端真实鼠标或键盘事件，终端输出本身不能触发打开。仅将通过检查的 HTTP(S) 地址交给 Tabby 的 `PlatformService.openExternal`，不监听端口，不执行来自服务端的命令。
- 使用 Tabby xterm 5 的 OSC 8 单元格信息。Tabby 升级、使用其他前端或在本地 shell 内手动执行 `ssh` 且隐藏 yanzi 状态栏时，可能只有客户端内置链接功能可用。若链接没有任何反应，先确认使用的是 Tabby 内置 SSH 配置，且插件已加载。
- 可在项目目录用 `node --test tests/tabby-links.test.js` 测试模拟点击、拖动、按键和地址过滤。实际 Windows 的浏览器启动和键鼠行为需在客户端验证。
