<div align="right"><strong>English</strong> | <a href="settings-reference.md">简体中文</a></div>

# Yanzi settings and keys

[Home](../README.md) · [Common changes](#common-changes) · [Configuration files](#configuration-files) · [Custom shortcuts](#custom-shortcuts) · [Workspace shortcuts](#workspace-shortcuts) · [MCP](#mcp)

In Preview, press `?` and choose **Settings**. From a shell, run `yanzi settings` or open the effective key list with `yanzi keys`.

![General settings showing the language, theme, hints and scroll speed, with categories on the left](images/en-settings.png)

## Common changes

| Goal | Steps |
| --- | --- |
| Hide the bottom bar for now | Press `?` in Preview and choose **Toggle hints**. New windows still use your saved preference |
| Hide it on every launch | Turn off **General → Shortcut hints** and press `s` |
| Scroll faster in Codex | Enter `5` in **General → Codex wheel speed**, save and relaunch. Enter `0` in the editor to restore native scrolling |
| Always start reading in Output | Turn off **Mode & focus → Remember reading focus** |
| Move down six lines with `6j` | Enable **Mode & focus → Normal counts instead of 1–6 tabs**. Use `Tab` for panes and `gt` / `gT` for tabs |
| Diagnose Shift+Space | Open **Advanced → Test terminal keys**. If it sends the same code as Space, use `h` or `←` to go back a page |

After a long jump with `J` from the outline, wait for the destination to settle before typing a count such as `12j`. In testing, an immediate count sometimes missed the target line.

Use `Tab` to select a category, `j` / `k` or the arrows to select a row, `←` / `→` to change a choice, `Enter` to edit and `/` to search. `Esc` cancels a step, `s` saves and `q` discards unsaved edits.

Most changes saved inside a session update every window in that workspace and future launches. Other workspaces keep their settings. Background mode and Codex wheel speed take effect on the next launch.

## Configuration files

The default directory is `~/.config/yanzi/` or `$XDG_CONFIG_HOME/yanzi/` if set. Preferences live in `settings.toml` and bindings in `keymap.toml`. The older `settings.json` is still read when the TOML preferences file is missing. Open a new window to try manual edits.

This `settings.toml` uses the system language, the Sage theme, a fivefold wheel multiplier and text-first PDF previews.

```toml
language = "auto"
theme = "sage"
hints = true
codex_speed = 5
pdf_text = true
```

### General, mode and focus

| Setting | Key | Default | Effect |
| --- | --- | --- | --- |
| Language | `language` | `"auto"` | Use `"en"` for English or `"auto"` to choose Chinese or English from the locale |
| Preview theme | `theme` | `"mist"` | Mist, Sage (`"sage"`), Apricot (`"apricot"`) or Classic blue (`"classic"`) |
| Default agent | `default_agent` | `"last"` | The picker and `yanzi new` use the last agent launched. Pin `"codex"`, `"claude"` or `"agy"` for future launches |
| Shortcut hints | `hints` | `true` | Show the shortcut bar on startup |
| Continue in background | `background` | `true` | Use the shared Codex daemon. Override once with `--no-daemon` |
| Codex wheel speed | `codex_speed` | Omitted | `0.1`–`20`. Remove the line for native speed. This affects only Codex |
| Remember reading focus | `remember_focus` | `true` | Start in Output on first entry, then remember the last reading pane |
| Normal counts instead of 1–6 tabs | `count_prefix` | `false` | Repeat supported movements `1`–`99` times in place of numeric shortcuts. Visual selections always support counts |

### Side, file browser, mouse and file rules

| Setting | Key | Default | Effect |
| --- | --- | --- | --- |
| Side width | `side_width` | `40` | Initial width as an integer percentage from `20` to `75` |
| Natural sort | `natural` | `true` | Sort `fig2` before `fig10` |
| Show hidden files | `hidden` | `false` | Press `.` in the browser for a temporary change |
| Fullscreen mouse paging | `mouse_pages` | `true` | Turn pages over the body of a fullscreen multi-page document. The client may intercept right-click |
| Open HTML as text | `html_text` | `false` | Start with text. Press `p` to switch the current view |
| Open PDF as text | `pdf_text` | `false` | Prefer extracted text. Scanned pages may have no text layer |
| Local terminal browser | `terminal_browser` | `[]` | Supply an installed command and arguments such as `["w3m"]`. The URL is appended. Over SSH the client handles URLs |

## Custom shortcuts

Search for an action with `/` and press `Enter` to change a key. Use `←` / `→` to select a binding, `a` to add one, `d` to remove it and `r` to restore that action. Press `?` to check effective keys. **Advanced** includes conflict checks and a full key reset.

By default, `F6` toggles modes and the Leader prefix is off. This `keymap.toml` example gives each mode a dedicated key. In Preview, `;c` opens Settings and `;b` toggles the hints. `H` / `L` move through Side reading history. `gT` / `gt` still switch tabs. Semicolons type normally in the composer.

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

| Scope | When it applies |
| --- | --- |
| `[global]` | Replaces the complete mode key set. Use `F1`–`F12`. The default is `F6 = "mode.toggle"` |
| `[preview]` | Ordinary Preview. Unlisted keys retain their defaults. Use `""` to remove a binding |
| `[preview.paged]` | Next and previous page in paginated documents |
| `[preview.paged.fullscreen]` | Fullscreen overrides for page keys |
| `[browser]` / `[visual]` | File browser and selection actions respectively |
| `[leader]` / `[leader.bindings]` | Preview prefix and its actions |

If key validation fails at startup, Yanzi reports the error and falls back to default bindings. Run `yanzi keys` to inspect the result.

## Workspace shortcuts

The defaults in Preview are `A` (`workspace.manage`), `<` (`workspace.previous`), `>` (`workspace.next`) and `Q` (`workspace.quit`). Remap them in Preview settings. The agent CLI handles input.

`background` controls the Codex daemon. Opening a second window or pressing `d` in the manager enables workspace persistence independently. Each window has its own Side state. Themes and key bindings are shared within the workspace.

In the manager, `1`–`9` switch by number. Digits in search remain text. Image and page controls `+`, `-` and PDF-only `M` map to `view.zoom_in`, `view.zoom_out` and `view.trim`. When zoomed in, movement keys pan and the line-start key (default `0`) resets the view.

## MCP

Opt in per client. Yanzi leaves agent settings untouched. For Codex, add the following to `~/.codex/config.toml` and start a new window with `yanzi --no-daemon new`. If needed, replace the command with the absolute path from `command -v yanzi`.

```toml
[mcp_servers.yanzi]
command = "yanzi"
args = ["mcp"]
env_vars = ["YANZI_SOCKET", "TMUX_PANE"]
```

Try “Show page 3 of report.pdf in Side” with a file in your project. The client runs `yanzi mcp` over stdio, with no listening network port. Other clients also need to forward both window variables above.

**Claude Code and agy** each have a registration command. Run the relevant one from your project shell, then open that agent in Yanzi. The MCP process needs to inherit `YANZI_SOCKET` and `TMUX_PANE`. Do not hard-code one pane’s values in a config file.

```sh
claude mcp add yanzi -- yanzi mcp
agy mcp add yanzi yanzi mcp
```

[Claude Code MCP](https://code.claude.com/docs/en/mcp) · [Antigravity CLI MCP](https://antigravity.google/docs/build-mcp-servers/)

| Tool | Behavior |
| --- | --- |
| `yanzi_preview` | Show a readable local file under the current working directory. Use one-based `line` or `page`, or set `view` to `table` or `text`. Keeps input focus and never opens an external app. An accepted request may still be rendering. |
| `yanzi_context` | Return Side visibility, up to six local project tabs and available line or page information. Only `include_selection=true` returns selected text, up to 2,048 characters. After `v` / `V` followed by `i`, the same view remembers the selection coordinates for up to 90 seconds. |
| `yanzi_windows` | List window numbers, agent types, project directory names and known states in this workspace. Conversation text stays private. |

**Shared Codex daemon** processes may lack window identity. Unverified calls fail by default. To accept the risk of directory matching, use `args = ["mcp", "--project-fallback"]`. Without identity this only allows a preview if exactly one window in attached workspaces matches the current directory and it is an active local Codex window. Reads remain disabled. Prefer the direct configuration above for multiple agents in the same directory.

Direct, unpinned connections follow `/new` and `/resume` within the same pane. Each thread keeps its own Side tabs. Until the first message registers a new thread, calls may return `no_active_window` to protect the previous thread. Connections using `CODEX_THREAD_ID` or `--project-fallback` stay pinned to the original thread.

When a tool returns `unavailable: true`, check `reason`. For `not_found` or `invalid_arguments`, verify the path or arguments and correct the call once. For `busy`, `outside_project`, `no_active_window` or `unavailable`, use a regular link without retrying.

### Optional display rules

The wheel includes [SKILL.md](../skills/yanzi-preview/SKILL.md). Run `yanzi mcp --skill` to print it to stdout. Choose the destination for your agent.

| Agent | Default personal skill file |
| --- | --- |
| Codex | `~/.codex/skills/yanzi-preview/SKILL.md` |
| [Claude Code](https://code.claude.com/docs/en/skills) | `~/.claude/skills/yanzi-preview/SKILL.md` |
| [agy](https://antigravity.google/docs/skills/) | `~/.gemini/config/skills/yanzi-preview/SKILL.md` |

The example installs the skill for Codex. For Claude Code or agy, set `skills_dir` to `"$HOME/.claude/skills"` or `"$HOME/.gemini/config/skills"` instead. The commands stop if the skill directory already exists.

```sh
skills_dir="${CODEX_HOME:-$HOME/.codex}/skills"
mkdir -p "$skills_dir" &&
  mkdir "$skills_dir/yanzi-preview" &&
  yanzi mcp --skill > "$skills_dir/yanzi-preview/SKILL.md"
```

The skill suggests showing one finished result in most replies, up to three with the key item last. It grants no permissions.
