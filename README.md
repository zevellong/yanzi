<div align="right"><strong>English</strong> | <a href="README.zh-CN.md">简体中文</a></div>

<h1 align="center">🐦 Yanzi</h1>

<p align="center"><strong>Enhanced previews for AI agent CLIs</strong><br>
Use Vim motions and Vimium-style link hints to read answers, follow links and preview files in your terminal.</p>

<p align="center"><a href="#features">Features</a> · <a href="#quick-start">Quick start</a> · <a href="#reading-and-previewing">Reading and previewing</a> · <a href="docs/settings-reference.en.md">Settings and keys</a> · <a href="#faq">FAQ</a></p>

Ask a question in Codex, Claude Code or agy as usual. Press <kbd>F6</kbd> to enter Preview and compare a chart on the right with the explanation on the left. Press <kbd>i</kbd> to pick up your draft where you left off.

![Codex shows five letter hints in Konsole, with a wind and solar chart open in the right pane](docs/images/en-hints.png)

*Captured in Konsole using a fictional project and offline sample data. Here `f` has already been pressed. Type `s` to open “Web report”. Labels depend on what's on screen.*

## Features

- **Vim and Vimium-style navigation** brings familiar reading and browsing controls to agent output.
- **In-terminal previews** put images, documents and tables alongside the answer.
- **Vomnibar-style search** covers open tabs and recent files and directories in the current window.
- **Keyboard and mouse support** lets you work entirely from the keyboard or use the mouse whenever you like.
- **A unified session picker** brings Codex, Claude Code and agy sessions together in one place.

## Quick start

Pick a Codex, Claude Code or agy session in one place. Yanzi starts the selected native CLI in a private tmux session. Keep your usual commands, login and project configuration.

### 1. Install

On Linux, start with [uv](https://docs.astral.sh/uv/), Git, tmux and one agent CLI you’ve signed in to. Run these commands **outside tmux**.

```sh
uv tool install git+https://github.com/zevellong/yanzi.git
yanzi
```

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

- Use `←` / `→` or `h` / `l` for agents and `↑` / `↓` or `k` / `j` for sessions. You can also click a tab, scroll and click a session.
- Press `Enter` to resume in the original project or `n` to start here. Use `/` to filter by title, path or ID, `Esc` to cancel a search, `r` to refresh and `q` to quit.
- The picker remembers the last agent you launched. Browsing and quitting leaves it unchanged. To pin a default, run `yanzi settings`, choose **General → Default agent** and press `s`.

| Task | Command |
| --- | --- |
| Open the unified picker | `yanzi` or `yanzi agents` |
| Start here with the default agent | `yanzi new` |
| Resume a specific Codex session | `yanzi resume THREAD_ID` |
| Open native Codex resume or Command Center | `yanzi --codex` or `yanzi --codex agents` |
| Start or resume Claude Code directly | `yanzi --claude` or `yanzi --claude --resume` |
| Open agy Agent View or start a session | `yanzi --agy` or `yanzi --agy new` |
| Run a new Codex session only while attached | `yanzi --no-daemon new` |
| Change preferences or shortcuts | `yanzi settings` or `yanzi keys` |

The default UI language is Simplified Chinese. For English, run `yanzi settings`, change **语言 / Language** to English and press `s`.

### 3. Try a preview

Run `yanzi new` in a project directory. When the composer appears, press `F6` → `t`, select a Markdown file or an image and press `Enter`. Press `i` to return to the prompt.

## Reading and previewing

**Type as usual in the Codex composer.** `/status` runs a command and `f` types a letter. `F6` switches between Insert and Preview. These are the defaults in Preview. Press `?` to find an action.

| Task | Keys |
| --- | --- |
| Move between Output and Side | `Tab` switches panes, `1` focuses Output, `2`–`5` select the first four tabs, `6` shows more |
| Read long output | `j` / `k` move down / up, `d` / `u` move half a screen, `gg` / `G` jump to the start / end |
| Navigate answers | `[` / `]` jump between answers, `{` / `}` between sections, `#` lists headings |
| Find text | `/` searches, `n` / `N` go to the next / previous match, `*` finds the word under the cursor |
| Follow a visible link | Press `f` and type a label to open a link, `yf` to copy its target or `gF` then `Enter` to open several local files |
| Search tabs and recent paths (Vomnibar) | Press `T` and type a query, use `↑` / `↓` to select, `Enter` to open or `Esc` to cancel |
| Select text | `v` selects characters, `V` selects lines, `o` swaps ends, `y` copies, `gv` restores the selection |
| Compare files | `H` / `L` move between tabs, `^` returns to the last tab |
| Manage previews | `F` toggles fullscreen, `x` closes a tab, `X` reopens a file, `q` hides Side, `Q` quits the workspace |
| Browse files | `t` opens the browser, `h` goes up, `l` enters, `.` toggles hidden files, `r` refreshes |
| Use a desktop app | In Side, `c` copies the path, `o` opens the default app, `O` lets you choose one |

**Press `Esc` to back out.** In Preview, it cancels the current action first, then leaves fullscreen or returns to Output. Press `i` or `F6` to type again. In the composer, Codex handles `Esc` and may interrupt a running turn.

### Find a chart you just viewed

Even after closing the tab for `power.png` in the screenshot, you can press `T` and type `pwr png` to find it again. You can skip letters in a filename and separate search terms with spaces. Add part of the parent directory to narrow down files with the same name. To find a phrase in the current text, use `/`.

### Find an answer and follow up

![Turn history with a formatted answer, the original question at the bottom and the chart still visible on the right](docs/images/en-history.png)

In Output, press `a` for the last completed answer. Press `a` again for the list, or `/` to search. In the detail view, `h` / `l` switch turns and `j` / `k` move between blocks.

- **Copy the whole answer.** From the composer, press `F6` → `1` → `a` → `y`. This copies the original Markdown, including everything off screen.
- **Reuse a question.** Press `e` to edit a copy or `i` to start a draft. `Ctrl+J` inserts a newline. `Enter` puts the draft in an empty Codex composer for you to review and send.
- **Keep your place.** Press `q` to return to your original position. `J` jumps to the selected passage in Output if it can be matched uniquely.

On a Linux desktop, press `o` in Output to read the latest completed answer in Typora, or `O` to pick another app. The Markdown copy lives under `/tmp`. Save it elsewhere to keep it.

History needs an identifiable Codex session on the machine running Yanzi. Over SSH, that means the server.

### Use the mouse alongside the keyboard

Click Output, Side or the composer to move focus. The wheel scrolls the pane under the pointer, so you can page through a report while keeping keyboard focus on the answer. Drag to select text or use `v` and `V` for precise selections.

In Side, releasing a mouse drag requests a copy. For a selection made with `v` or `V`, press `y` to copy. Over SSH, Yanzi can confirm only that tmux saved the selection. If you cannot paste locally in Tabby, press `F` to expand Side, hold `Shift` while dragging and use the terminal’s Copy command.

Side refreshes the visible text file when idle. It pauses while you select text or type a search. You can also clear the selection and press `r` to reload manually.

For multi-page PDF and static HTML previews, `Space` goes forward and `Shift+Space` goes back in both split and fullscreen views. If your terminal sends the same code for both keys, use `←` / `→`. Press `p` to switch between page layout and searchable text.

## Preview tools

| File | How to view it |
| --- | --- |
| PNG, JPEG, WebP and other images | Chafa with Sixel for graphics. Chafa or Pillow can fall back to character cells |
| PDF | Install Poppler's `pdfinfo`, `pdftoppm` and `pdftotext` for pages and extracted text |
| Local HTML | PySide6 with Qt WebEngine and Qt PDF for static layout. Scripts and external resources are restricted. Use a browser for interactive pages |
| Markdown, source, JSON, CSV, TSV | Read, search and follow recognized local paths. Large previews are truncated |
| Directories, ZIP | Browse directories or list archive entries |
| DOCX, PPTX and other desktop formats | Use `o` or `O` to open in a desktop app |

## FAQ

**Will my task keep running if I close the terminal?**

By default, Yanzi connects to the shared Codex daemon. It cleans up its private tmux on exit. Work can continue while the daemon stays healthy. Run `yanzi` and select the session to reconnect. For a new task that stops on close, run `yanzi --no-daemon new` or turn off **Continue in background**.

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
