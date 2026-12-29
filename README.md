<div align="right"><strong>English</strong> | <a href="README.zh-CN.md">简体中文</a></div>

<h1 align="center">🐦 Yanzi</h1>

<p align="center"><strong>Enhanced previews for AI agent CLIs</strong><br>
Use Vim motions and Vimium-style link hints to read answers, follow links and preview files in your terminal.</p>

<p align="center"><a href="#features">Features</a> · <a href="#quick-start">Quick start</a> · <a href="#reading-and-previewing">Reading and previewing</a> · <a href="#work-with-multiple-agents">Multiple agents</a> · <a href="#preview-tools">Preview tools</a> · <a href="#agent-previews-with-mcp">MCP</a> · <a href="docs/settings-reference.en.md">Settings and keys</a> · <a href="#faq">FAQ</a></p>

Use Codex, Claude Code or agy as usual. To check a reply, press <kbd>F6</kbd> for Preview and <kbd>f</kbd> to follow a link. Press <kbd>i</kbd> to pick up your draft where you left off.

![Jump from an MCP note to code, find and copy a function, zoom into a chart, check a CSV, switch agents and resume the draft](docs/images/en-demo.gif)

[Watch the 1080p MP4](docs/images/en-demo.mp4) · 18 seconds · 25 fps

*Recorded in Konsole with offline sample data. A script calls Yanzi MCP and simulates the other agent windows.*

## Features

- **Read long answers with Vim and Vimium controls.** Navigate, follow links and copy text from the keyboard, or click, scroll and drag to select.
- **Check files side by side.** View charts, PDFs, HTML, tables and highlighted source lines beside the answer, even over SSH.
- **Find a preview again.** Vomnibar-style search covers open tabs and recently viewed files and directories in the current window.
- **Start from a project.** Bookmark a directory and open Codex, Claude Code or agy there without changing directories first. Each agent window keeps its own previews.
- **Let the agent choose what to show.** With [optional MCP tools](#agent-previews-with-mcp), the agent can open a report or pin a temporary comparison while you keep typing.

## Quick start

Pick a Codex, Claude Code or agy session in one place. Yanzi starts the selected native CLI in a private tmux session. Keep your usual commands, login and project configuration.

### 1. Install

On Linux, start with [uv](https://docs.astral.sh/uv/), Git, tmux and one agent CLI you’ve signed in to. Run these commands **outside tmux**.

```sh
uv tool install git+https://github.com/zevellong/yanzi.git
yanzi doctor
yanzi
```

`yanzi doctor` checks tmux, agent CLIs, session indexes and optional viewers locally. Use `yanzi doctor --json` for scripts. The interface follows your locale by default. Choose Chinese or English in `yanzi settings`.

The installer handles Python dependencies. Yanzi finds `codex`, `claude` and `agy` on your `PATH`. Install only the CLI you use. If the shell cannot find `yanzi`, run `uv tool update-shell` and reopen your terminal.

<details>
<summary>Preview tools, updates, removal and source installs</summary>

- Use Python 3.11+ (uv can provision it) and tmux with `mouse_hyperlink` and `display-popup`. The screenshots use Codex 0.180.0 and tmux 3.8a.
- For images and PDFs, install Chafa and Poppler. Use `sudo pacman -S tmux chafa poppler` on Arch Linux or `sudo apt install tmux chafa poppler-utils` on Debian / Ubuntu. See [preview tools](#preview-tools).
- To render static HTML layouts, add `--with PySide6` after `install`. The default install shows HTML as text and skips the large Qt download.
- From a checkout, run `uv tool install .` in the project root. Use `uv tool upgrade yanzi` to update the GitHub install or `uv tool uninstall yanzi` to remove it.
- Codex connects to the shared daemon by default. Use `yanzi --no-daemon` for a standalone session.

</details>

### 2. Choose a session

![The session picker with agent tabs, recent sessions, projects and timestamps](docs/images/en-sessions.png)

*The picker shown here lists sessions by agent. In the development build, the Projects tab on the far left also lets you start from a bookmarked directory.*

- Use `←` / `→` or `h` / `l` for agents and `↑` / `↓` or `k` / `j` for sessions. You can also click a tab, scroll and click a session.
- Press `s` to open settings and return to the picker after saving. Gold marks approval or input requests, cyan marks active turns, red marks failures and gray marks completed turns.
- The Codex **Last turn** column refreshes visible rows every two seconds without reordering them. It reads local paginated history. Missing records show **Unknown**. Approval and input requests appear only when Codex records them.
- Press `Enter` to resume in the original project or `n` to choose a new working directory. Use `/` to filter by title, path or ID, `Esc` to cancel a search, `r` to refresh and `q` to quit.
- The picker remembers the last agent you launched. Browsing and quitting leaves it unchanged. To pin a default, run `yanzi settings`, choose **General → Default agent** and press `s`.

| Task | Command |
| --- | --- |
| Open the unified picker | `yanzi` or `yanzi agents` |
| Start here with the default agent | `yanzi new` |
| Resume a specific Codex session | `yanzi resume THREAD_ID` |
| Open native Codex resume or Command Center | `yanzi --codex` or `yanzi --codex agents` |
| Start or resume Claude Code directly | `yanzi --claude`, `yanzi --claude new` or `yanzi --claude --resume` |
| Open agy Agent View or start a session | `yanzi --agy` or `yanzi --agy new` |
| Start Codex without its shared daemon | `yanzi --no-daemon new` |
| Change preferences or shortcuts | `yanzi settings` or `yanzi keys` |

**Start from anywhere.** In the leftmost Projects tab, star a project with `b` or add a directory with `a`. Search with `/`, press `Enter` to browse sessions across agents for that directory, or press `n` to start there.

From an agent tab, press `n`, then `Enter` for the current directory, `1–9` for a saved project, `p` for a path with `Tab` completion or `t` for a private scratch folder. Temporary sessions stay out of Yanzi’s history. The native CLI may still record them. See [Projects and scratch sessions](docs/settings-reference.en.md#projects-and-scratch-sessions).

Common flags such as `yanzi --yolo` still work directly. Unknown flags stop before daemon startup. Use `yanzi --codex ...` for other native Codex options.

### 3. Try a preview

Run `yanzi new` in a project directory. When the composer appears, press `F6` → `t`, select a Markdown file or an image and press `Enter`. Press `i` to return to the prompt.

## Work with multiple agents

Press `F6` for Preview, then `A` for Agent windows. Press `n` to choose the new window’s working directory. Switch agents with Left / Right or press `r` to resume an existing session. You can run agy alongside two Codex windows and Claude Code. Each window keeps its own draft, Side tabs, directory, reading position and selection.

| Where | Actions |
| --- | --- |
| Preview | `<` / `>` cycle through agent windows, `H` / `L` switch Side tabs, `i` returns to input |
| Agent windows | `1`–`9` jump by window number, `/` filters the list, `j` / `k` or arrow keys select, `Enter` or a click switches windows, `Esc` goes back |
| Agent windows | `s` reopens the session picker to replace the current window. If the target is open, switch to it and keep both windows |
| Agent windows | `R` previews a workspace reload. Save drafts first. Press `R` again to confirm. See [workspace shortcuts](docs/settings-reference.en.md#workspace-shortcuts) |
| Agent windows | `x` closes the selected window, `d` detaches the workspace, `Q` closes all windows. Confirm closing with `y` |
| Session picker | Left / right choose the agent. Up / down and Enter resume a session. Press `n` to choose a directory, starting with the originating window’s folder |

A footer badge like `[2/4 · ⚠1]` means you are in window 2 of 4 and one other window needs approval or input. Only verified local Codex turn records contribute to this count. Claude Code and agy show as open. Side chats and subagents do not count as windows.

![Four agent windows with one pending Codex approval highlighted in amber](docs/images/en-manager.png)

## Reading and previewing

**Check the footer before pressing a key.** Amber text on a dark background marks `INSERT`. In `PREVIEW`, the focused Output or Side uses the theme highlight. In a split, the active border changes from amber to cyan even when hints are hidden.

**Type as usual in your agent CLI.** In Codex, `/status` runs a command and `f` types a letter. `F6` switches between Insert and Preview. Press `?` for common actions, then `Enter` for Settings. Use `Tab` to see all shortcuts by group or `/` to search. The table below shows the defaults in Preview.

| Task | Keys |
| --- | --- |
| Move between Output and Side | `Tab` switches panes, `1` focuses Output, `2`–`5` select the first four tabs, `6` shows more |
| Read long output | `j` / `k` move down / up, `d` / `u` move half a screen, `gg` / `G` jump to the start / end |
| Jump to an answer | In Codex Output, `[` jumps to the previous answer. If the current answer starts above the screen, `[` returns to its start first. `]` jumps to the next answer. Jumps keep a nearby question in view (up to 3 lines) or leave 2 lines above the answer for longer prompts and tool progress. Use `z[` / `z]` to center it |
| Navigate sections | `{` / `}` jump between sections, `#` lists headings |
| Find text | `/` searches, `n` / `N` go to the next / previous match, `*` finds the word under the cursor |
| Follow a visible link | Press `f` and type a label to open a link, `yf` to copy its target or `gF` then `Enter` to open several local files |
| Search tabs and recent paths (Vomnibar) | Press `T` and type a query, use `↑` / `↓` to select, `Enter` to open or `Esc` to cancel |
| Select text | `v` selects characters, `V` selects lines, `o` swaps ends, `y` copies, `gv` restores the selection |
| Compare files | `H` / `L` move between tabs, `^` returns to the last tab |
| Manage previews | `F` toggles fullscreen, `x` closes a tab, `X` reopens a file, `q` hides Side, `Q` quits a single window or opens the exit menu |
| Browse files | `t` opens the browser, `h` goes up, `l` enters, `.` toggles hidden files, `r` refreshes |
| Use a desktop app | In Side, `c` copies the path, `o` opens the default app, `O` lets you choose one |

**Press `Esc` to back out.** In Preview, it cancels the current action first, then leaves fullscreen or returns to Output. Press `i` or `F6` to type again. In the composer, your CLI handles `Esc` and may interrupt a running turn.

**Keep reading in Side while Codex works.** When you enter Preview at the bottom, Yanzi checks local paginated Codex history about every two seconds. It refreshes Output on completion, failure, interruption or a request for your input when safe, keeping focus in Side. Background windows catch up when you switch back. Scrolling up, searching or selecting text keeps your place. Press `G` in Output to catch up or `i` to return to the composer. In the composer, click `New activity` or press `Ctrl+End` to jump to the bottom.

### Find a chart you just viewed

Suppose you just closed `power.png`. Press `T` and type `pwr png` to find it again. You can skip letters in a filename and separate search terms with spaces. Add part of the parent directory to narrow down files with the same name. To find a phrase in the current text, use `/`.

### Find an answer and follow up

![Turn history with a formatted answer, the original question at the bottom and the chart still visible on the right](docs/images/en-history.png)

In Output, press `a` for the last completed answer. Press `a` again for the list, or `/` to search. In the detail view, `h` / `l` switch turns and `j` / `k` move between blocks.

- **Copy the whole answer.** From the composer, press `F6` → `1` → `a` → `y`. This copies the original Markdown, including everything off screen.
- **Reuse a question.** Press `e` to edit a copy or `i` to start a draft. `Ctrl+J` inserts a newline. `Enter` puts the draft in an empty Codex composer for you to review and send.
- **Keep your place.** Press `q` to return to your original position. `J` jumps to the selected passage in Output if it can be matched uniquely.

On a Linux desktop, press `o` in Output to read the latest completed answer in your default Markdown app, or `O` to pick another app. The Markdown copy lives under `/tmp`. Save it elsewhere to keep it.

History needs an identifiable Codex session on the machine running Yanzi. Over SSH, that means the server.

### Use the mouse alongside the keyboard

Click Output, Side or the composer to move focus. The wheel scrolls the pane under the pointer, so you can page through a report while keeping keyboard focus on the answer. Drag to select text or use `v` and `V` for precise selections.

With the default Codex keys, `/btw` and `/side` temporarily hide the file preview. Click a linked image or file path in the chat to switch back to the preview with your tabs intact. To return to the chat from the composer, press `Ctrl+X`, release it, then press `s`.

In Side, releasing a mouse drag requests a copy. For a selection made with `v` or `V`, press `y` to copy. Over SSH, Yanzi can confirm only that tmux saved the selection. If you cannot paste locally in Tabby, press `F` to expand Side, hold `Shift` while dragging and use the terminal’s Copy command.

Side refreshes the visible text file when idle. It pauses while you select text or type a search. You can also clear the selection and press `r` to reload manually.

For multi-page PDF and static HTML previews, `Space` goes forward and `Shift+Space` goes back in both split and fullscreen views. At fit size, you can also use `←` / `→`. Press `p` to switch between page layout and searchable text.

**Read the small print.** In images, PDFs and HTML layouts, use `+` / `-` to zoom. Pan with `h j k l` or the arrows, then press `0` or `Esc` to fit the page. Yanzi trims white PDF margins by default. Press `M` to compare the original page. Space still turns pages while zoomed in.

Press `R` for Fast previews on a slow SSH connection. Select text in Output or Side, or press `v` and drag on an image. Press `e` to prepare a question without sending it. Press `B` to review the last completed local Codex turn. See [quality, selections and review](docs/settings-reference.en.md#quality-and-remote-previews).

![Line 142 highlighted in forecast.py beside the original answer](docs/images/en-code.png)

<details>
<summary>See the CSV from this answer and a chart preview</summary>

![Aligned station data and visible column count in Side](docs/images/en-table.png)

![Vimium-style link hints beside a chart](docs/images/en-hints.png)

</details>

## Preview tools

| File | How to view it |
| --- | --- |
| PNG, JPEG, WebP and other images | Local Konsole 26.12.0 and newer prefer Kitty graphics. Other environments keep using Chafa Sixel or character previews |
| PDF | Install Poppler's `pdfinfo`, `pdftoppm` and `pdftotext` for pages and extracted text |
| Local HTML | PySide6 with Qt WebEngine and Qt PDF for static layout sized to the pane. Scripts and external resources are restricted. Use a browser for interactive pages |
| Markdown and text | Read, search and follow local links. Large text previews show the first 160,000 bytes |
| Source and config files | Common formats get syntax colors and line numbers in panes at least 36 columns wide. Click `auth.py:142` or use `f` on `auth.py#L142` to see line numbers and a highlighted target. Long or minified files fall back to plain text |
| CSV and TSV | Preview up to 500 records including the header. A count of `3/6` means three of six columns are visible. Press `F` for fullscreen. Press `p` for raw text. Line links open the raw view |
| Directories, ZIP | Browse directories or list archive entries |
| DOCX, PPTX and other desktop formats | Use `o` or `O` to open in a desktop app |

The Kitty terminal is optional. SSH and web clients do not select Kitty graphics automatically. On a compatible client, try `YANZI_IMAGE=kitty yanzi`. Use `YANZI_IMAGE=sixel yanzi` or `YANZI_IMAGE=symbols yanzi` to override it.

## Agent previews with MCP

With MCP enabled, an agent can show a chart, highlight a line of code or pin a temporary comparison with `yanzi_note` in Side. Your cursor stays in the input box.

Try it for one Codex session without changing global settings. Run `/mcp` to check for all four tools.

```sh
yanzi --codex --no-daemon new \
  -c 'mcp_servers.yanzi={command="yanzi",args=["mcp"],env_vars=["YANZI_SOCKET","TMUX_PANE"]}'
```

Ask “Pin a comparison of the two options in Side and link to the original design.” See [MCP setup for Claude Code and agy, optional skill and troubleshooting](docs/settings-reference.en.md#mcp).

## FAQ

**Will my task keep running if I close the terminal?**

| Situation | Terminal closes or SSH drops | `Q` in Preview | Exit inside the agent |
| --- | --- | --- | --- |
| One regular window | Workspace closes. Codex daemon jobs may continue | Exit immediately | Close workspace |
| One nonpersistent Codex window with `--no-daemon` | Foreground work may stop | Exit immediately | Close workspace |
| Two or more windows | Workspace stays running | Enter or `d` detaches, `x` closes current, `Q` closes all | Close this window only |
| One persistent window | Workspace stays running | Exit immediately | Close workspace |

Press `F6` → `A` → `d` to keep a single window running. Persistence also survives a return to one window. `--no-daemon` controls only the Codex daemon connection. Closing windows from the multi-window menu requires `y` and may stop foreground work. Session history is preserved.

Run `yanzi` as the same user on the same host and select the running workspace at the top. Only one client can attach at a time. Use `yanzi doctor` to list workspaces and `yanzi doctor --clean` to remove verified stale workspaces.

**How do I open web links on my own computer over SSH?**

In Tabby, try `Shift` + click on the URL. File previews run on the remote host and desktop actions are limited. On slow connections, `Shift` + drag selects text locally in Tabby. See the [optional Tabby plugin](tabby-yanzi-links/README.md) for more client features. Windows has yet to be tested on hardware.

**Can I use a browser?**

With ttyd installed, run `yanzi --web --no-open`. Follow the printed SSH tunnel instructions and open the address in your local browser. You'll see the same terminal interface. Restart the command after the connection ends.

**Can I change keys or hide the hints?**

Press `?` in Preview and choose **Settings**, or run `yanzi settings`. Choose **Toggle hints** for a temporary change. See [settings and keys](docs/settings-reference.en.md).

**Where can I check on subagents?**

In supported Codex sessions, press `?` and choose **Subagents** to check progress. Choose **Sidebar** for native Codex chat. Side manages file previews separately.

**Do all agents support the same features?**

All three share the picker, terminal reading, link hints and Side previews. Turn history, section jumps, native sidebar chat and subagent actions depend on Codex. The picker reads local session indexes and records. If a session is missing, try the native picker. Direct Codex flags such as `yanzi --yolo` stay with Codex. Permission flags never carry over to another agent.

---

[MIT License](LICENSE) · [Settings](docs/settings-reference.en.md) · Documentation layout inspired by [Mux0](https://github.com/10xChengTu/Mux0)
