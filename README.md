<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/banner-dark.svg">
    <img src="assets/banner-light.svg" width="100%" alt="mac-care. A storage bar with two pieces lifted out of it: unused development caches and old AI sessions, planned but not deleted yet. Figures are illustrative.">
  </picture>
</p>

**mac-care is a [Claude Code](https://code.claude.com) skill that cleans and maintains your Mac by talking it through with you.** It measures what fills or slows the machine, tells you what each item is and what you lose without it, then deletes only the exact list you approved.

![macOS 15 or later](https://img.shields.io/badge/macOS-15_or_later-1C1F23?logo=apple&logoColor=white) ![Python standard library only](https://img.shields.io/badge/Python-standard_library_only-2F7DE1?logo=python&logoColor=white) [![MIT license](https://img.shields.io/badge/license-MIT-2B9A62)](LICENSE)

## Install

```bash
git clone https://github.com/OmegazonCMoi/mac-care.git ~/.claude/skills/mac-care
```

Then, in Claude Code:

```text
/mac-care
```

You need Claude Code, macOS 15 or later, and Apple's `python3` (`xcode-select --install` if it is missing). Keep the folder at that exact path: the confirmation hook refers to it.

## Modules

`/mac-care` alone runs a full checkup and asks where to start. Add a module name to go straight to it. Claude answers in the language you write in.

| | Command | What it looks at |
| :-: | :- | :- |
| <img src="assets/icons/cleanup.svg" width="36" alt=""> | `/mac-care cleanup` | App caches, logs older than 30 days, data left behind by apps you removed |
| <img src="assets/icons/ai.svg" width="36" alt=""> | `/mac-care ai` | Past Claude Code sessions, replaced versions of Codex and Cursor Agent, local models |
| <img src="assets/icons/large-files.svg" width="36" alt=""> | `/mac-care large-files` | Files of 100 MB and up, selected for you in the Finder. You do the sorting |
| <img src="assets/icons/apps.svg" width="36" alt=""> | `/mac-care apps` | Apps by size and last opening, with the commands and services tied to them |
| <img src="assets/icons/startup.svg" width="36" alt=""> | `/mac-care startup` | Login items, background services, launch files whose program is gone |
| <img src="assets/icons/performance.svg" width="36" alt=""> | `/mac-care performance` | Memory, swap, processor, uptime, and which maintenance task fits your symptom |
| <img src="assets/icons/dev.svg" width="36" alt=""> | `/mac-care dev` | npm, Homebrew, CocoaPods, NuGet, Cargo, Xcode, simulators, Docker build cache |

## How a cleanup goes

1. **Measure.** Read-only commands list what can go, with sizes and dates.
2. **Decide.** Claude explains each group and asks. Your answers are saved, so an interrupted audit picks up where it stopped.
3. **Plan.** A simulation prints the exact paths, what is excluded, and the expected gain:

   ```text
   npm cache
     id: npm-cache
     estimated gain: 9.4 GB · method: native command
     loss: Downloaded again at the next npm install.
     command: npm cache clean --force
       ~/.npm/_cacache
   Old Codex 0.163.0-aarch64-apple-darwin
     id: codex-old:releases/0.163.0-aarch64-apple-darwin
     estimated gain: 340.9 MB · method: Trash
     loss: No going back to this version without downloading it again.
     paths:
       ~/.codex/packages/standalone/releases/0.163.0-aarch64-apple-darwin

   TOTAL: 9.4 GB freed right away, 340.9 MB once the Trash is emptied.
   Nothing has been deleted.
   ```

4. **Apply.** After your approval, the plan runs and mac-care compares the estimate with the space you really gained.

## What protects your files

- **A short list of deletable places.** Everything else is refused, including Documents, Desktop, Pictures, your projects, Mail, Messages and keychains.
- **A plan cannot drift.** Its token covers the exact items, paths and commands, and expires after 30 minutes. If anything changed, you get a new plan to approve.
- **Whatever is in use stays.** Open files, running tools and Claude sessions that may still be open are excluded.
- **Risky names stay too.** Anything that looks like a secret, a database or a backup is refused, and so are symbolic links and caches that contain a Git repository.
- **The Trash by default.** Only caches that rebuild themselves are erased directly. Simulators and Homebrew apps are removed by their own tools, which is permanent, and Claude says so first.
- **No `sudo` and no network code** in the engine.

While the skill is active, a hook also makes Claude Code ask you before any common destructive command. It is a safety net, not a sandbox: it does not recognize every possible form.

## What it leaves alone

Mac cleaners often offer these. mac-care explains them instead of running them.

| Task | Why |
| :- | :- |
| Free up purgeable space | macOS does it by itself when it needs the room |
| Remove language files | It breaks the app's signature to save a few hundred KB |
| Delete system caches and logs | They belong to macOS, which rotates them. The gain is negligible |
| Flush DNS, reindex Spotlight, repair permissions | Useful for one precise symptom, and they need your password. You get the command to run yourself |

It does not look for malware.

## Privacy

The engine reads names, sizes and dates, never the contents of your documents. Personal files only appear as totals per folder. Decisions stay on your Mac in `~/.local/state/mac-care`, with app and folder names replaced by a salted hash.

Claude Code does send the conversation to the model, so the names of apps, caches and archives that the engine prints are part of it. For an audit that stays entirely on your Mac, run the engine yourself:

```bash
~/.claude/skills/mac-care/scripts/maccare.py overview
~/.claude/skills/mac-care/scripts/maccare.py items
~/.claude/skills/mac-care/scripts/maccare.py --help
```

## Add a tool

Known items live in [`scripts/catalog.json`](scripts/catalog.json). One entry is enough for a new cache:

```json
{"id": "my-tool", "cat": "dev", "level": "safe", "title": "My Tool cache",
 "paths": ["~/.cache/my-tool"], "what": "What it is for.", "loss": "What is lost."}
```

The [reference guide](references/guide.md) covers every field. Then run the tests, which work on a fake home folder:

```bash
/usr/bin/python3 ~/.claude/skills/mac-care/scripts/test_maccare.py
```

## License

[MIT](LICENSE). An independent project, not affiliated with Apple, Anthropic or MacPaw. CleanMyMac is a trademark of MacPaw.
