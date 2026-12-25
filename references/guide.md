# Reference guide

## Free space, purgeable space, snapshots

- **Free**: available right now. It is the only measure used for the actual gain.
- **Purgeable**: files macOS can delete by itself (iCloud copies already online, system caches, snapshots). The Finder adds it to "available" space, hence different figures. Nothing to do.
- **Local Time Machine snapshots**: they hold on to the blocks of deleted files, so a cleanup may give nothing back right away. They expire within about 24 hours. Do not delete them to gain space: they are backups.
- **APFS clones and links**: two copies can share the same blocks. `du` counts them twice, so the actual gain can be lower than the estimate (pnpm stores, project copies).

## Partial measurements

macOS protects some folders (Mail, Messages, Safari, app containers). `overview` reports them instead of counting them as zero. To measure everything: System Settings > Privacy & Security > Full Disk Access, turn on the terminal application, then relaunch it. That right applies to everything this terminal launches: removing it after the audit is reasonable. macOS may also ask for access to the Desktop or Downloads; declining breaks nothing.

## How reliable the indicators are

| Indicator | What it is worth |
| :- | :- |
| `opened…` | Spotlight date. Reliable when it exists. |
| `last opened: unknown` | Common after an update or for a Safari extension (used without being opened: ad blockers). Ask. |
| `settings modified…` | A hint of activity, not proof that it was opened. |
| `no matching application` | Guessed from the name. May belong to a command-line tool, a game or one of the user's projects. |
| `BLOCKED: open files` | A process is using it. Quit the application, then make a new plan. |

## What the engine does not do

| Case | Steps |
| :- | :- |
| App from the App Store or owned by root | `open -R '/Applications/X.app'`, then drag it to the Trash; the Finder asks for the password. |
| Python from python.org | Check that `python3 --version` and the virtual environments do not use that version. Finder > Go to Folder `/Library/Frameworks/Python.framework/Versions`, Trash, then the `Python 3.x` folder in Applications. |
| MAMP and other composite folders | `htdocs` and `db` contain sites and databases. Export, then use the uninstaller. |
| Services in `/Library/LaunchAgents` and `LaunchDaemons` | System Settings > General > Login Items & Extensions, or the app's uninstaller. |
| Docker | `docker system df` details the usage. Images and containers are sorted in Docker Desktop. Never delete a volume without knowing which database it holds. |
| Ollama | `ollama list`, then the user runs `ollama rm <model>`. |
| iPhone/iPad backups | Finder > device > Manage Backups. |
| `/System/Library/AssetsV2` | Apple Intelligence models, voices, simulator runtimes. Managed by System Settings and by `simruntime:`. |
| `/private/var/vm` | Virtual memory and sleep. A restart shrinks it. |
| `overview` folder without an identifier | Show it with `open -R`; the user decides in the Finder. |

Useful simulator that is too full: in Simulator, Device > Erase All Content and Settings empties it without deleting it.

## Privacy

- The engine has no network code. It turns off telemetry and automatic updates in the tools it launches (`brew`, `npm`, `go`).
- `~/.local/state/mac-care/state.json` (readable by the user only) keeps: start date, decisions, totals per category. App and folder identifiers are replaced there by a salted hash. A hash avoids a readable inventory; it is not encryption. Decisions expire after 180 days.
- **Limit to state plainly if the question comes up**: Claude Code sends the conversation to the model, so whatever the engine prints (names of applications, caches and archives, sizes) is part of it, as well as of the local session history. For an audit with no output at all, run the script yourself in Terminal: every command works there without Claude.

## Architecture

| File | Role |
| :- | :- |
| `modules/*.md` | One procedure per module, read only when it is needed. |
| `scripts/maccare.py` | Engine: measuring, guardrails, plan, execution, state. Apple's Python, no dependency. |
| `scripts/catalog.json` | What is known and how to explain it. |
| `scripts/guard.py` | Hook: confirmation shown by Claude Code for `apply` and any common destructive command. |
| `scripts/test_maccare.py` | Tests on a fake home folder. |

The hook stays active until the end of the conversation: `/clear` removes it. It is referenced at `~/.claude/skills/mac-care`; if the skill is moved, fix that path in `SKILL.md`.

The `plan` token is tied to the exact items, paths, inodes and commands, and expires after 30 minutes. `apply` recomputes everything and refuses the slightest difference.

## Adding a catalog entry

```json
{"id":"my-tool","cat":"ai","level":"safe","title":"My Tool cache","paths":["~/.cache/my-tool"],
 "what":"What it is for.","loss":"What is lost."}
```

- `cat`: `ai` (`ai` module); `dev`, `xcode`, `simulators`, `docker` (`dev` module); `caches`, `logs`, `system` (`cleanup` module).
- `level`: `safe` (recreated by itself, direct deletion), `ask` (depends on habits, Trash), `info` (never deleted).
- Optional: `cmd` (native command, as a list), `cmd_only` (hide if the tool is missing), `split` (one item per path), `quit` (processes to quit), `older_days`, `old_versions` (keeps the newest version and the one a link points to), `upto` (the size is a maximum).
- A path outside `ALLOWED` in `maccare.py` is refused: widening that list is a security decision.

Then: `/usr/bin/python3 ~/.claude/skills/mac-care/scripts/test_maccare.py`
