<div align="right"><strong>English</strong> | <a href="settings-reference.md">简体中文</a></div>

# Yanzi settings and keys

[Home](../README.md) · [Common changes](#common-changes) · [Configuration files](#configuration-files) · [Custom shortcuts](#custom-shortcuts) · [Workspace shortcuts](#workspace-shortcuts) · [Projects and scratch sessions](#projects-and-scratch-sessions) · [MCP](#mcp)

In Preview, press `?` then `Enter` to open **Settings**. **Quick** adapts to the focused pane and file type. **All keys** groups your current bindings by task. A dash (`—`) marks an action you can run from the menu without a shortcut. Dimmed actions are unavailable in the current pane.

- Press `Tab` or `1` / `2` to switch between **Quick** and **All keys**. Use `h` / `l` or the left and right arrows to move between columns. In a single column the arrows switch pages.
- Select with `j` / `k`, the up and down arrows or the wheel. Press `Enter` or click to run an action. Page through long lists with `Space` / `u` or `PgDn` / `PgUp`.
- Press `/` to search both pages by label, key or action ID. `Esc` leaves search first, then closes help.

From a shell, run `yanzi settings` or open the effective key list with `yanzi keys`.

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

Side uses the print styles of local HTML files and leaves page scripts disabled. Press `o` on a local desktop to interact with slides, Plotly or ECharts in your browser. Over SSH or without a desktop, press `c` to copy the path.

Automatic directory previews accept up to 8 MiB for HTML and 128 MiB for PDFs and images. For larger files, the browser shows the size. Press `Enter` to try a full tab, which has no such file size limit. The image decoder still enforces a 48 MP limit. If layout times out or a component is unavailable, Side explains the issue and tries to show extracted text.

## Quality and remote previews

Press `R` (`view.quality`) in a Side image or page layout to cycle Auto → Fast → Balanced → HD for that window. To persist a preference, save it in **Side files** or add this section at the end of `settings.toml`.

```toml
[preview]
quality = "auto"
local_quality = "hd"
ssh_quality = "balanced"
progressive = true
idle_upgrade_ms = 500
diagnostics = false
```

Auto chooses HD locally and Balanced over SSH. Reattaching updates the client detection. Set `ssh_quality` to `"fast"` on a slow connection to keep Fast even when idle.

Repeated page, zoom and pan inputs are combined. Fast frames appear during a burst, then the target quality resumes after 500 ms. With `progressive = false`, coalescing still works at the target quality. The delay accepts 100–5000 ms. Frames already handed to the terminal cannot be withdrawn.

| Mode | Image sample limit, long edge | PDF samples, fit / zoom | Symbol colors |
| --- | ---: | ---: | --- |
| Fast | 720 px | 800 / 800 px | 16 |
| Balanced | 1280 px | 1400 / 1400 px | 240 |
| HD | 2400 px | 1650 / 3300 px | Truecolor |

Kitty scales to the display area. Sixel limits palette and sampling cost and uses repeated pixels to preserve the display area. Actual dimensions depend on the terminal and pane.

Enable `diagnostics` for total frame time, encoding time within that total and image payload size in the footer. Cache hits show `cache`. Each private window directory contains a bounded `frames.jsonl`, reset around 256 KiB and removed on window cleanup. It records protocol, quality, cache status, timings, payload bytes and whole-frame output bytes (zero for dropped frames). Paths and contents are excluded. Measure SSH wire traffic and client display latency separately.

## Ask about a selection and review a turn

- Press `F6` for Preview. In Output or Side, select text with `v`, `V` or the mouse, then press `e` (`view.ask`) to quote up to 2,048 characters in a question. You can quote errors or answers directly in Output. If Yanzi cannot verify the selection it asks you to select again, keeping old clipboard contents out of the question.
- Side includes the path and available source line numbers. Without a selection, `e` references the visible text range, current PDF page or highlighted path in the file browser. Tables quote the rendered selection. In a PDF, press `p` for selectable text.
- Clicking a file link in Output keeps the composer focused in Insert. Click Side to focus it. In Preview, opening a file link focuses Side automatically.
- In Side, press `V` after jumping to `demo.py:142` to start at line 142. Search or click first to start `v` at a match or a specific character. With no visible target, selection starts about a third of the way down the visible text. Gold marks the moving end. Press `o` to swap ends or `Space` to anchor the selection at the moving end. Repeat the active `v` or `V` to cancel. Double-click for a word or triple-click for a line. Releasing a drag copies the text and keeps it ready for `e`.
- For a bitmap, press `v` and drag a rectangle. Check the gold border after release. Press `e` for a path and estimated left, top, right and bottom percentages in the oriented original, including after zoom and pan. `Esc` clears the region. No image is uploaded automatically.
- Yanzi fills only a verified empty main Codex composer. Review and press Enter yourself. If a draft exists, the screen is uncertain or another CLI is active, Yanzi copies the prompt. Press `i` to return to input, then paste manually. Clipboard access over SSH depends on the terminal.
- Press `y` to copy just the selection. In Side, a successful fill or copy clears the selection. Use `gv` to restore it in the same text view at the same width. If copying fails, the Side selection stays active. In turn history, `e` still edits the original question.
- In Preview, press `B` (`view.review`) to inspect the last completed turn of a local Codex thread with paginated history. Successful structured file operations and files linked in the reply appear separately. Shell writes may be absent. Deleted files have no preview, and other links show current files. This runs on demand without a project scan or model call.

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

### Switch sessions and reload

Press `F6` for Preview and `A` for Agent windows. These actions apply only outside the manager's search field. In Preview, `Q` still exits a single window directly and `R` still changes quality.

- **Picked the wrong session? Press `s`** to reopen the current agent's history or the previous project filter. Back out with `Esc` without losing the draft. Selecting an open session switches to it and keeps both windows. For other sessions Yanzi starts the candidate before replacing the originating window. When prompted, press `y` to replace, `n` to keep both or `Esc` to cancel. Failed startup checks keep the original window. Replacing a single window preserves its disconnect policy.
- **After editing the source, press `R`**. Review the agent, project, restore mode and draft warnings for each window. Press uppercase `R` again to confirm or `Esc` to cancel. This rebuilds the workspace with its window order, active window, directories, persistence and Codex `--no-daemon` mode. Local Codex uses a verified live session ID. Claude Code and agy use explicit launch IDs only, which may differ after an in-app switch. A window without an ID starts fresh in its directory. External Codex servers do not support reload.
- **Save drafts and let foreground tasks finish first.** Reload closes the original CLIs and discards unsent drafts, Side tabs, notes and reading positions. Foreground jobs may stop. Yanzi does not replay prompts or extra flags such as `--yolo`. To keep everything running, detach with `A` → `d`.
- Each workspace launched from source keeps its own runtime copy until closed. Edits to the checkout do not change running windows. Reattaching retains that copy. Installed Python packages skip this step. If staging fails, Yanzi tries to reattach to the old workspace. If the launcher itself is broken, repair it and run `yanzi` to reconnect. After the old CLI releases a session, native resume may still require login or other interaction.

## Projects and scratch sessions

Use `h` / `l`, Left / Right or a click to change tabs. Projects groups local history by full working directory. Same-name folders and subdirectories stay separate. Bookmarks appear first, then recent projects. Last turn reflects the newest session only when Codex provides a verified status.

- Use `b` to star or unstar a project and `a` to add a folder. Unstarring keeps the files and sessions. Use `/` to find a name or path, `Enter` to see the project's sessions and `Esc` to return.
- Press `n` on a project or in its session list to start there. Yanzi uses the project’s preferred agent, then the most recent agent, then the launcher default. Bookmarks do not enable `--yolo`.
- On an agent tab, `n` keeps the selected agent. Press `Enter` or `.` for the current directory, `1–9` for the first nine bookmarks or the arrow keys for more. The same chooser opens with `F6` → `A` → `n`. Use Left / Right to change agents and `r` to resume a session.
- Press `p` to type a literal path, including `~/`, spaces, absolute or relative paths. `Tab` prefers prefixes, then fuzzy matches in the current directory. Select with Up / Down, complete with `Tab` and accept with `Enter`. `Ctrl+U` clears the field. Confirm folder creation with `y`. `Esc` goes back one level.
- Press `t` for a new folder under `$XDG_STATE_HOME/yanzi/scratch/` (default `~/.local/state/yanzi/scratch/`). Yanzi hides these sessions from its history and projects. Detached workspaces remain available. Closing the workspace removes empty scratch directories only. Files remain, and native agents may retain transcripts and logs.

Bookmarks use file order in `~/.config/yanzi/projects.toml` (respects `XDG_CONFIG_HOME`). Optional fields include a short `name` and an `agent` of `codex`, `claude` or `agy`. Press `r` in Projects to reload changes.

```toml
[[projects]]
path = "~/Projects/weather"
name = "Weather"
agent = "codex"
```

## MCP

### Try one Codex session

Run this from your project directory. It leaves global settings unchanged. In Codex, run `/mcp` and look for `yanzi: connected (4 tools)`.

```sh
yanzi --codex --no-daemon new \
  -c 'mcp_servers.yanzi={command="yanzi",args=["mcp"],env_vars=["YANZI_SOCKET","TMUX_PANE"]}'
```

### Four prompts to try

Use your own file and page number. For code, try “Highlight line 142 of `src/auth.py` in Side.” The comparison prompt also works in an empty project.

1. “Show page 3 of `report.pdf` in Side.”
2. “Compare retries with a fixed delay and exponential backoff in a temporary Side card. Link the original design and code lines if available.”
3. “Explain the error I selected in Side with `v`.” Select text, press `i`, then ask.
4. “Which agent windows are open in this workspace?”

### Set up your agent

**Codex** · Add this block to `~/.codex/config.toml`, then run `yanzi --codex --no-daemon new`.

```toml
[mcp_servers.yanzi]
command = "yanzi"
args = ["mcp"]
env_vars = ["YANZI_SOCKET", "TMUX_PANE"]
```

**Claude Code and agy** each have a registration command. Run the relevant one from your project shell, then open that agent in Yanzi. The MCP process needs to inherit `YANZI_SOCKET` and `TMUX_PANE`. Do not hard-code one pane’s values in a config file.

```sh
claude mcp add yanzi -- yanzi mcp
agy mcp add yanzi yanzi mcp
```

[Claude Code MCP](https://code.claude.com/docs/en/mcp) · [Antigravity CLI MCP](https://antigravity.google/docs/build-mcp-servers/)

### Tools and temporary cards

| Tool | Behavior |
| --- | --- |
| `yanzi_preview` | Show a readable local file under the current working directory. Use one-based `line` or `page`, or set `view` to `table` or `text`. Keeps input focus and never opens an external app. An accepted request may still be rendering. |
| `yanzi_note` | Pin a temporary comparison without taking focus. Supply `title`, `content` and optionally `format` (default `md`). |
| `yanzi_context` | Return Side visibility, up to six local project tabs and available line or page information. Ask for selected text only when needed. |
| `yanzi_windows` | List window numbers, agent types, project directory names and known states in this workspace. Conversation text stays private. |

`count` counts all open project file tabs. `tabs` lists at most six. Temporary cards have their own `notes` list and the current card’s title in `note`. A single visible card can therefore give `visible: true` and `count: 0`.

**Temporary cards** appear as ✦ tabs. In Preview, press `T` and search by title or type `note`. Click a link or use `f` to follow it. Press `^` to return, `1` for Output or `i` to type. Relative links use the project directory where the card was created.

```json
{"title":"Design review","content":"[Original](docs/design.md#L40) vs `src/auth.py:142`"}
```

Use up to 40 characters for the title and 64 KiB of UTF-8 for the body. Formats include Markdown, plain text, diff, CSV, TSV, JSON and common source languages. HTML and SVG are disabled. Reusing a title updates that thread's card. Each window holds up to eight cards across its threads. Press `x` to close one and free a slot.

### Troubleshooting in 30 seconds

| Symptom | What to check |
| --- | --- |
| Is Yanzi connected? | In Codex or [Claude Code](https://code.claude.com/docs/en/mcp), use `/mcp` and inspect the Yanzi tools. This build has four. If only three appear, check whether the installed build includes `yanzi_note` and restart the agent after updating. |
| Command not found | Run `command -v yanzi` in your shell. Use the absolute path for the MCP server command if the client cannot find `~/.local/bin`. |
| `no_active_window` | Start the agent inside Yanzi and switch to its window. After `/new`, send the first message. For a shared Codex daemon try `yanzi --codex --no-daemon new` with the configuration above. |
| `busy` | Finish the active search, selection or side chat. Press `i` to return to input before asking again. |
| `note_limit` | Close a card with `x` or update one by reusing its title in the same thread. |

When `unavailable: true`, check `reason`. For `not_found` or `invalid_arguments`, verify the path or arguments and correct the call once. For `busy`, `note_limit`, `outside_project`, `no_active_window` or `unavailable`, avoid automatic retries. Leave a link or the comparison in the reply.

**Shared Codex daemon** · If no window identity reaches the server, the default is to decline. With `args = ["mcp", "--project-fallback"]`, a file or card can be shown only when a single attached window matches the working directory and it is the active local Codex window. Reads remain disabled without identity. Prefer a direct connection when multiple agents share a project.

Direct, unpinned connections follow `/new` and `/resume` in the same pane. Each thread keeps its own Side tabs. Connections using `CODEX_THREAD_ID` or `--project-fallback` stay pinned to the original thread.

### Privacy and scope

- Yanzi MCP uses local stdio and a private workspace socket. It listens on no network port. Tool results go to the requesting agent.
- `yanzi_preview` only reads files within the current project directory. It rejects paths and symlinks that resolve outside it. The tools cannot launch desktop apps or run arbitrary commands.
- Selection text requires `include_selection=true` and is capped at 2,048 characters. After `v` or `V` followed by `i`, the same view can recover the selection for up to 90 seconds. Cards live in Side memory until closed. Detaching keeps Side alive.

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

### Turn off MCP or the skill

A one-session trial ends when that Codex process exits. For a saved setup, undo only the registration you added, then restart the agent.

| Agent | Remove the registration |
| --- | --- |
| Codex | Remove the `[mcp_servers.yanzi]` block from `~/.codex/config.toml`. |
| Claude Code | Run `claude mcp remove yanzi` in the project where you registered it. |
| agy | Run `agy mcp remove yanzi`. |

To disable only the skill, move its `yanzi-preview` directory out of the skills folder listed above. The MCP tools remain available.
