# agentlog

> **English** | [中文](README_zh.md)

Capture CLI agent conversations into the project directory they ran in.

When you run coding agents (CodeBuddy, pi, Claude Code, OpenCode, …) from many
different working directories, it is easy to forget *where* a conversation
happened. Also, many agents print their "thinking"/reasoning inline, which
clutters the scrollback and pollutes any transcript you keep.

`agentlog` watches each agent's own transcript files (JSONL) in the background
and renders a clean file per conversation window, placed under the project
folder it belongs to. It:

- keeps **only the user/assistant conversation** (questions & answers),
- **optionally keeps thinking/reasoning** (dropped by default),
- supports multiple output formats (**txt**, **Markdown**, **JSON**),
- puts every message on **Beijing time** (`UTC+8`),
- runs as a tiny **background daemon** (no console window) that starts at logon,
  so you never toggle it per session or per agent.

## Output layout

```
agent_logs/<agent>/<bottom-3-path-components>.<format>
```

The filename is just the last three path components of the project directory
(joined with `-`), because the agent is implied by the containing folder and
you are unlikely to run two conversations in the same project at once.

Example: a session run in `/path/to/your/project/v2` becomes
`claude/your-project-v2.txt`.

### Output formats

| Format | Extension | Description |
|--------|-----------|-------------|
| txt | `.txt` | Plain text, compact and simple |
| Markdown | `.md` | Markdown format, well-structured for reading |
| JSON | `.json` | JSON format, easy for programmatic processing |

### Thinking content

By default, thinking/reasoning content is not included. When enabled, files
are saved to the `_thinking` subfolder:

```
agent_logs/<agent>/<file>.md          # Without thinking
agent_logs/<agent>/_thinking/<file>.md # With thinking
```

Each file starts with metadata, then the conversation (Markdown by default):

````markdown
# Agent Conversation Log

- **Agent:** claude
- **Path:** `/path/to/your/project/v2`
- **Session:** `<session-id>`
- **Start (Beijing):** 2026-08-17 11:50:03
- **Messages:** 12

---

## [2026-08-17 11:50:15] User

How do I ...

## [2026-08-17 11:50:31] Assistant

You can ...
````

## Requirements

- Python 3.8+ (tested on 3.13), **standard library only** — no `pip install`.
- **Windows**: auto-start uses a shortcut in your personal **Startup folder**
  (no admin needed).
- **Linux / WSL** uses a systemd user service when available. Containers
  without systemd can start the daemon when an interactive shell opens.

## Install & run

```bash
# 1. clone / copy this folder anywhere
git clone <repository-url> agentlog
cd agentlog

# 2. one-time scan (good for a quick test)
python agentlog.py once

# 3. start the background daemon + enable logon auto-start
python agentlog.py install
```

That is it. The daemon polls every 5 seconds; idle CPU is ~0. On Linux/WSL
the same commands work with `python3`. Run `python3 agentlog.py status` to
see which startup method was configured.

- With systemd, `install` enables the user service and requests lingering
  for unattended boot. Without lingering, login may be required.
- In containers such as AutoDL without systemd, `install` adds a marked
  command to `~/.bashrc`, the Bash login profile and, when applicable,
  `~/.zshrc`. Opening an interactive shell starts a stopped daemon.
  `uninstall` removes the marked lines.
- For startup before login, add the absolute command printed by the installer
  to the platform's per-boot script if available. With shell startup alone,
  the proxy is unavailable until you open a terminal.

> **Why a Startup-folder shortcut and not the registry `Run` key?**
> Some machines run a startup manager (e.g. Lenovo's "smart" services) that
> silently moves unknown `Run`-key entries into a disabled list within seconds.
> A `.lnk` in `shell:startup` is not swept that way. `install` falls back to
> the registry `Run` key only if the Startup folder is not writable.

## Commands

| Command | Description |
| --- | --- |
| `python agentlog.py run` | Foreground watch loop (used internally by the daemon) |
| `python agentlog.py once` | Single scan, then exit (useful for testing) |
| `python agentlog.py start` | Launch the background daemon now |
| `python agentlog.py stop` | Stop the background daemon |
| `python agentlog.py status` | Daemon / auto-start / proxy health |
| `python agentlog.py install` | Enable logon auto-start + start now |
| `python agentlog.py uninstall` | Stop + remove the auto-start entry |
| `python agentlog.py route` | How to point each agent's API at the local routing proxy |
| `python agentlog.py gui-shortcut` | Create a double-click GUI launcher (repo dir + Desktop, Windows) |
| `python agentlog.py build-icon <img>` | Regenerate `agentlog.ico` (tray/window/shortcut) from an image |

### CLI arguments

```bash
# Generate multiple formats at once
python agentlog.py once -f txt md json

# Include thinking content
python agentlog.py once -t

# Combine options
python agentlog.py once -f txt md -t
```

| Argument | Description |
|----------|-------------|
| `-f, --format` | Output format(s), can be multiple: `txt` `md` `json` (default: md) |
| `-t, --include-thinking` | Include thinking/reasoning content (default: excluded) |

## GUI

Install the optional Qt desktop to use the full interface with the existing
launcher and shortcuts:

```bash
python -m pip install -r requirements-gui.txt
python agentlog_gui.py
```

The Qt desktop has sidebar navigation, an archive table, and a detail / text
preview pane. Without Qt, the standard-library interface remains available;
`python agentlog_gui.py --classic` explicitly selects that interface.

Interface texts are **bilingual (Chinese / English)**: switch under
"Preferences → Interface language" and restart the UI; the default follows
the system language.

**Preferences → Appearance** offers a live preview before applying:

- One continuous wallpaper behind the sidebar, integrated title bar, content,
  and status bar; translucent surfaces take their tint from the wallpaper.
- Independent blur, overlay, panel opacity, and cover / contain controls.
  The default keeps image details rather than heavily blurring them.
- Automatic, light, and dark schemes. Text, controls, icons, and panels switch
  together based on image or solid-color brightness.
- Eight persistent solid-color presets, plus up to 12 custom favorite colors.
  Custom colors are added to favorites; right-click a favorite to remove it.
- Missing images fall back to a readable solid background with a message.

Appearance, scheme, and favorites are saved to `agentlog_gui.json` only after
Apply. Cancel leaves the current appearance intact. Legacy heavy blur and opaque
panels migrate to lighter defaults once; subsequently saved choices are preserved.
The integrated title bar supports native dragging, maximize / restore, and edge
resizing.

Search filters as you type. `Ctrl+F` focuses search; `F5` refreshes the current
view. Session parsing and scans run in the background.

### Single instance GUI

The GUI ensures only one instance runs at a time. If an instance is already
running (including minimized to tray), launching again will automatically
restore the existing window.

### Double-click to run

Prefer not to open a terminal? Generate a launcher you can just double-click —
it runs via `pythonw`, so there is **no black console window**:

```bash
python agentlog.py gui-shortcut
```

This creates `agentlog-gui.lnk` next to the repo and `agentlog GUI.lnk` on the
Desktop. Double-click either to launch the GUI. The icon comes from
`agentlog.ico` shipped in the repo.

### Changing the icon

The tray, window title bar, and shortcut all use `agentlog.ico` in the repo.
To use your own image (e.g. an anime avatar), regenerate it with Pillow
(only needed at build time — not at runtime):

```bash
python agentlog.py build-icon /path/to/your-image.jpg
```

Then re-run `gui-shortcut` so the launcher picks up the new icon.

## Single instance

`agentlog` guarantees exactly one daemon at a time. If one is already running
when you run `start` or `install`, you are prompted to either **restart** it
(kill the old process and start a fresh one) or **cancel** this run. The
interactive prompt is skipped in non-interactive shells (the existing daemon is
left running). Under the hood a Windows named mutex prevents two daemons from
ever running at once, so even concurrent triggers (e.g. the Startup shortcut
and a manual `start`) cannot spin up duplicates.

## Adding / tweaking agents

No code edit needed. Copy the example and adjust globs or the parser:

```bash
cp agents.example.json agents.json   # optional; edit to taste
```

`agents.json` overrides or adds entries from the built-in `DEFAULT_AGENTS`.
Each entry:

```json
{
  "name": "custom-cli",
  "parser": "generic",
  "globs": ["~/.custom-cli/sessions/**/*.jsonl"]
}
```

`parser` is one of `codebuddy`, `pi`, `claude`, `opencode`, `codex`, or `generic`
(the last is a best-effort fallback for any `message/role/content` JSONL, e.g.
future agents like mimo or custom CLIs).

> **opencode note**: recent opencode versions store sessions in a SQLite
> database (default `~/.local/share/opencode/opencode.db`) instead of JSONL.
> `agentlog` reads that database directly — no configuration needed. Only
> `text` parts (user / assistant answers) are kept; `reasoning` (thinking) and
> `tool` (tool calls) parts are dropped.

## How thinking is dropped

Each parser keeps only `user`/`assistant` messages. It additionally:

- skips `reasoning`/`thinking` events entirely,
- skips `tool_use` / `tool_result` (and pi's `toolResult`) blocks,
- drops assistant text that is just narration immediately before a tool call
  (the "thinking out loud" lines),
- ignores `subagents/` directories (those are internal chatter, not standalone
  conversations).

## Prune tiny conversations (manual)

Conversation groups with **<= 5 messages** whose newest message is older than
**24 hours** can be pruned manually: the export files are removed and a state
marker blocks regeneration on later scans (until the conversation gets new
messages). **Nothing is deleted automatically** - you confirm first:

- **GUI**: the **"清理小会话"** button right of the search button - a dialog
  lists the affected files and count before anything happens;
- **CLI**: `python agentlog.py prune`

Two kinds of targets are cleaned:

1. live-source groups matching "<=N messages and older than 24h" (the age
   guard protects ongoing conversations);
2. **orphan files** - exports whose source transcripts are already gone
   (e.g. a deleted project), judged by the header message count and file age.

Both thresholds are adjustable (`agentlog/config.py`, or via environment
variables):

| Option | Default | Environment variable |
|---|---|---|
| `MIN_MESSAGES` | `5` | `AGENTLOG_MIN_MSGS` |
| `PRUNE_AFTER_HOURS` | `24` | `AGENTLOG_PRUNE_HOURS` |

Prunes are logged in `agentlog.log` with a `[prune]` prefix.

Preview and result dialogs explain kept files too, even when nothing is eligible:
for example, "Removed 8 archives; kept 3 small archives active within 24 hours."
The count is questions plus answers, not conversation rounds. Custom thresholds
are reflected in the feedback. Other skip reasons and file failures are reported
separately. JSON exports are supported; orphan age uses actual message dates when
available. Failed deletions are not reported as successes. Scans and cleanup share
a state transaction so stale daemon snapshots do not overwrite prune markers.

```bash
python agentlog.py prune --dry-run   # inspect candidates and kept-file counts
```

## Runtime logs

`agentlog.log` is separate from conversation archives. Entries include Beijing time,
severity, process ID, export activity, cleanup summaries, proxy status and exception
tracebacks, without full prompts, answers or authorization headers. At 2 MiB the log
rotates with up to three backups. Rotation is retried later if an older window still
holds the file open; new entries are retained.
Detached console output uses `agentlog.console.log` so long-lived handles do not
prevent runtime log rotation on Windows.

- Qt: service menu or tray menu -> **View runtime log** (read-only, refresh/open).
- Classic GUI: **运行日志** button at the bottom.
- CLI: `python agentlog.py logs --lines 100`.

Logs, rotated backups and runtime lock files are ignored by Git.

## Desktop agents and IDEs

WorkBuddy's local `~/.workbuddy/projects/**/*.jsonl` transcripts are now scanned
automatically into `agent_logs/workbuddy/`; set `WORKBUDDY_HOME` for a custom root.
Codex CLI, desktop and IDE extension sessions use the existing Codex rollout
reader under `~/.codex/sessions` and `archived_sessions` (`CODEX_HOME` supported).
The library and session filters keep a single `codex` option; their Agent column
shows `Codex CLI`, `Codex IDE`, or `Codex CLI + IDE` for merged copies with unique
content from both. The archive stores this separately as `Client`, keeping the
`codex` folder and Agent family unchanged. CodeBuddy and WorkBuddy stay separate.
If IDE metadata such as `source: vscode` conflicts with a CLI originator such as
`codex-tui`, the frontend is uncertain and remains `codex`. Unknown origins also
remain `codex` rather than being guessed. User-confirmed labels can be set per
session ID with `client_overrides` in the Codex entry of ignored `agents.json`:
`"client_overrides": {"<session-id>": "Codex CLI"}` (or `Codex IDE`). Keep the
entry's existing `name`, `parser` and `globs`; restart the daemon/GUI after editing.
Mirrored Codex rollouts are deduplicated by session ID: CLI content wins for
repeated/conflicting messages, while unique IDE continuations remain included.
This applies to archives, session lists and the daily view. Source labels describe
the rollout's origin, not which frontend sent each message in a shared file.
Cloud-only conversations that are not saved to these files cannot be read.

**ChatGPT desktop chats are not Codex IDE transcripts.** The ChatGPT Chat/Work
history shown in the desktop sidebar is currently not collected by agentlog.
Finding three local Codex rollouts does not mean the rest of the ChatGPT history
has been scanned. [OpenAI's product guide](https://help.openai.com/en/articles/20001275-chatgpt-work-and-codex)
describes the separate histories. Eligible accounts can use the
[official data export](https://help.openai.com/en/articles/7260999-exporting-your-chatgpt-history-and-data)
to obtain chat files; automatic import of that export is not implemented here.
The local API proxy only captures requests explicitly sent through it; installing
it does not capture a signed-in ChatGPT desktop session.

TRAE's local store is detected, but the version on this machine uses a nonstandard,
possibly encrypted database format. It is explicitly shown as unsupported;
installation detection does not imply successful chat capture. If an app supports
a custom API endpoint, the general proxy below can record future requests.

## Daily conversations and export

Open **Daily conversations** in the GUI sidebar. It defaults to today, with a
calendar, previous/next day and Today controls. Expand **agent -> conversation**
to read complete messages for that day, and search project names or message text.
The standard-library classic GUI has the same feature in its Daily conversations
tab, using a `YYYY-MM-DD` date field.

To export several conversations together, click **Multi-select** in the desktop
daily view. It switches to **Export selection**: drag a selection box from empty
space in the list, use **Shift** to select a range, or **Ctrl** to add/remove
individual rows. The selection count and preview show what will be exported.
Selecting an agent includes its currently visible conversations; selecting both
a group and its child exports each conversation once. Search retains matching
selected rows and drops hidden selections. Choose **Export** to save the combined
selection as Markdown, TXT or JSON. Changing the date clears the batch selection.
The classic GUI also supports selecting multiple rows with Ctrl/Shift.
Markdown keeps the date → agent → conversation → message outline; headings inside
message text are nested below it, while code blocks keep their original content.

- Dates use actual message timestamps in Beijing time (UTC+8), never file mtime
  or the conversation's start date. Cross-day chats show only that day's messages.
- Undated messages are omitted with a read warning; dates are never guessed.
- API capture takes precedence for matching Q/A content. Native transcripts fill
  uncaptured turns (including free models, subscription credits and older history).
  Matching preserves native session boundaries and message times across midnight;
  repeated short questions are matched to their nearest native timestamp.
- Export the whole day, one agent, or one conversation as Markdown, TXT or JSON.
  Exports include project/source metadata and user/assistant text, without
  reasoning or tool payloads. No automatic summary is generated.
- Original sources are read directly, including short sessions without exports.
- Select a conversation to see the exact day's time range and switch its other
  active dates. Original files remain complete and are never split or rewritten.
- Double-click a conversation or use **Open full conversation** for its complete
  archive; **Original source** opens JSONL files, or the containing directory for
  OpenCode's SQLite store. Each selection labels its capture channel.

```bash
python agentlog.py daily
python agentlog.py daily --date 2026-12-03 --agent codex
python agentlog.py daily --date 2026-12-03 --output exports/daily/2026-12-03.md
python agentlog.py daily --date 2026-12-03 -f json --output exports/daily/2026-12-03.json
```

Restart the daemon after updating. Exit and reopen an existing GUI to load the
new navigation entry.

## Local routing proxy

### Is Magpie required?

**No. Magpie is optional and is not an agentlog dependency.** Choose any of:

The optional model gateway referenced here is [yetone/magpie](https://github.com/yetone/magpie).
See that repository for installation and gateway configuration. agentlog does not
bundle or automatically install Magpie.

- **Native transcripts only:** supported CLIs/IDEs are read from local JSONL or
  SQLite, without changing API settings. This works for subscription/credit-based
  tools such as CodeBuddy too.
- **Direct API:** use a base URL such as
  `http://127.0.0.1:8765/my-cli/api.example.com/v1`, keeping the original API key
  and model. agentlog forwards to that provider directly.
- **Existing gateway:** optionally chain Magpie or another local/remote gateway
  behind agentlog. The gateway must support the client's API protocol; agentlog
  does not convert protocols.

Magpie hosts/ports in examples are placeholders, not requirements. Machine-specific
upstreams live in ignored `routes.json` or the user's CLI configuration; credentials
are not committed. A running proxy does not automatically route every installed
app: configure each API endpoint explicitly. Native logs fill uncaptured turns;
past network requests cannot be recovered retroactively.

The daemon starts a local HTTP reverse proxy on `127.0.0.1:8765`. It supports
**any agent name**, without registering a parser, when the CLI can use a custom
API base URL and one of these protocols:

| Protocol | Recorded endpoints | Transport |
|---|---|---|
| Anthropic | `.../messages` | JSON / SSE |
| OpenAI Chat Completions | `.../chat/completions` | JSON / SSE |
| OpenAI Responses | `.../responses` | JSON / SSE |
| Gemini | `...:generateContent`, `...:streamGenerateContent` | JSON / SSE |

API paths may have provider-specific prefixes and query strings. Request bodies,
authentication and response bytes pass through; recording excludes tool payloads
and reasoning. Short conversations without tools are kept. Failed HTTP calls are
forwarded without being recorded as conversation turns. Other HTTP endpoints are
forwarded without capture. WebSocket, proprietary and encrypted application
protocols are not supported; use HTTP/SSE or native transcript ingestion instead.

Installing agentlog does **not** intercept every CLI on the device. Each CLI needs
either a supported local transcript source or an API base URL pointing here.
Routing only captures future requests; native ingestion can also recover history.

```bash
python agentlog.py route   # connection instructions
python agentlog.py status  # daemon and proxy availability
```

Built-in defaults include `/claude` -> Anthropic, `/codex` -> OpenAI and `/gemini`
-> Google. For other providers use:

```text
http://127.0.0.1:8765/<any-agent>/<provider-host>/<API path>
# Example Chat Completions base URL:
http://127.0.0.1:8765/my-cli/api.openai.com/v1
```

Names use letters, digits, `_` and `-`. The agent name becomes the output folder.
Explicit host routes use HTTPS, except `localhost` / `127.0.0.1` which use HTTP.

### Reuse an existing gateway

To chain through an existing router such as Magpie, copy `routes.example.json`
to `routes.json` and enter the gateway's actual HTTP address. For example:

```json
{
  "routes": {
    "my-cli": {"upstream": "http://127.0.0.1:8045"},
    "custom-cli": {"upstream": "https://relay.example.com/api"}
  }
}
```

`8045` is only an example; use your gateway's port. Point the CLI at
`http://127.0.0.1:8765/my-cli/v1`, retaining its existing credentials and model.
A request to `/my-cli/v1/responses` then goes to the gateway's `/v1/responses`.
The upstream prefix is prepended to the API path; include `/v1` only once.
Named routes take precedence over default/explicit host routes, apply on the
next request, and do not require entries in `agents.json`. No model or protocol
conversion is performed; the upstream must understand the client's protocol.

### Codex and project attribution

Codex is now supported natively: agentlog reads `session_meta`, `response_item`
and older `event_msg` rollouts under `$CODEX_HOME/sessions` and
`$CODEX_HOME/archived_sessions` (default `~/.codex`). No routing or authentication
changes are needed. `~/.config/codex/sessions` is also searched. The daemon and
GUI both discover agents through the same `agents.json` registry.

For optional Codex API routing, edit the **existing provider** in `config.toml`
to use `base_url = "http://127.0.0.1:8765/codex/v1"`, keep
`wire_api = "responses"`, and set `supports_websockets = false`. If using a custom
provider/gateway, configure a `codex` named route to its original upstream first.
Keep the existing authentication; native logging is preferable for subscription
sessions and transports that cannot use this HTTP proxy.

The project path is resolved in this order:

1. `X-Agentlog-Cwd` HTTP header (URL-encode non-ASCII paths).
2. Request `cwd` / `metadata.cwd`, then prompt path declarations such as `<cwd>`.
3. Optional `routes.<agent>.cwd` fallback.
4. `(unknown)` when the client supplies no path.

A route's fixed `cwd` is suitable for a single project only. Clients used across
projects should send the current directory per request or use native transcripts.

Captured turns are stored in `capture/<agent>/<YYYYMMDD>.jsonl`, then exported
under `agent_logs/<agent>/` on the next scan. Capture aggregates by `(agent, cwd)`
across days, retaining native-only questions/answers in the same full archive.
Matching duplicates prefer API content. Separate native exports are suppressed
for covered projects; remove the capture data to resume native-only ingestion. The daemon
must stay running while a CLI uses its proxy. Set `AGENTLOG_PROXY=0` to disable
it, or `AGENTLOG_PROXY_PORT` to change the port.

Protocol references: [OpenAI streaming](https://developers.openai.com/api/docs/guides/streaming-responses),
[Codex provider configuration](https://developers.openai.com/codex/config-reference),
[Gemini generateContent](https://ai.google.dev/api/generate-content).

CodeBuddy/WorkBuddy internal command notices, model-switch messages, tool retries
and background-task notifications are filtered by their explicit markers, without
discarding real English conversation. OpenCode supports legacy `message/part`,
inline v2 `session_message.content`, and normalized `session_part` content. Tool
steps are not final answers; failures without a final reply are not fabricated.

## Files

```
agentlog.py / agentlog_gui.py   # thin entry points (shortcuts/commands unchanged)
agentlog/                       # core package
  config.py                     # paths, toggles, mutable run options (set_options)
  timeutil.py  extract.py       # time/path helpers, content extraction & titles
  parsers/                      # per-agent parsers (codebuddy/pi/claude/opencode/codex/generic)
  opencode_db.py  capture.py    # opencode SQLite ingestion, proxy capture ingestion
  export.py  daemon.py          # rendering/exports, scan orchestration & watch loop
  winapi.py  cli.py             # Windows/POSIX integration, command line
  gui/                          # GUI (app window / tray / sessions data layer)
agentlog_proxy.py               # local routing proxy (HTTP forwarding + Q/A capture)
tests/                          # regression tests (stdlib unittest)
agentlog.ico  agents.example.json
agent_logs/                     # generated exports
capture/                        # raw Q/A turns captured by the proxy
```

## Development & tests

```bash
python -m unittest discover tests   # run the regression tests (Windows/Linux)
```

Adding an agent means a parser module in `agentlog/parsers/` plus a registry
entry - or just adjusting globs via `agents.json` (see above).

## License

MIT — see [LICENSE](LICENSE).
