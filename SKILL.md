---
name: mac-care
description: Interactive macOS maintenance, 100% local, in the spirit of CleanMyMac. Modules - basic cleanup (caches, logs, leftovers), AI tool junk (Claude, Codex, Cursor), large files, unused applications, login and background items, performance, development and Xcode caches. Use when the user wants to free up space, find out what fills or slows down their Mac, uninstall applications, sort out what launches at startup, or resume an interrupted audit. Triggers include "clean my Mac", "my Mac is full", "my Mac is slow", "login items", "uninstall unused apps", "what's using my storage", and in French "nettoie mon Mac", "mon Mac est plein", "mon Mac rame", "libérer de l'espace". Measures, explains, asks, then deletes only what was approved.
argument-hint: "[cleanup | ai | large-files | apps | startup | performance | dev]"
allowed-tools: Bash("${CLAUDE_SKILL_DIR}/scripts/maccare.py" status) Bash("${CLAUDE_SKILL_DIR}/scripts/maccare.py" overview) Bash("${CLAUDE_SKILL_DIR}/scripts/maccare.py" items) Bash("${CLAUDE_SKILL_DIR}/scripts/maccare.py" items *) Bash("${CLAUDE_SKILL_DIR}/scripts/maccare.py" apps) Bash("${CLAUDE_SKILL_DIR}/scripts/maccare.py" startup) Bash("${CLAUDE_SKILL_DIR}/scripts/maccare.py" perf) Bash("${CLAUDE_SKILL_DIR}/scripts/maccare.py" large) Bash("${CLAUDE_SKILL_DIR}/scripts/maccare.py" large *) Bash("${CLAUDE_SKILL_DIR}/scripts/maccare.py" plan *) Bash("${CLAUDE_SKILL_DIR}/scripts/maccare.py" decide *)
disallowed-tools: WebFetch WebSearch mcp__*
hooks:
  PreToolUse:
    - matcher: "Bash"
      hooks:
        - type: command
          command: '"$HOME/.claude/skills/mac-care/scripts/guard.py"'
          timeout: 10
---

# Mac care

Guide the user through maintaining their Mac. A report is not enough: explain, recommend, ask, act once approved, measure. Reply in the user's language.

Recorded state: !`"${CLAUDE_SKILL_DIR}/scripts/maccare.py" status`

Request: $ARGUMENTS

## Modules

Read the module's file before running it, and only that one.

| Module | For | File | Measure |
| :- | :- | :- | :- |
| `cleanup` | caches, logs, app leftovers | [modules/cleanup.md](modules/cleanup.md) | `items cleanup` |
| `ai` | Claude Code, Codex, Cursor, local models | [modules/ai.md](modules/ai.md) | `items ai` |
| `large-files` | large files in the home folder | [modules/large-files.md](modules/large-files.md) | `large` |
| `apps` | uninstalling unused apps | [modules/apps.md](modules/apps.md) | `apps` |
| `startup` | login items, background items | [modules/startup.md](modules/startup.md) | `startup` |
| `performance` | slowness, maintenance tasks | [modules/performance.md](modules/performance.md) | `perf` |
| `dev` | npm, Homebrew, Xcode, simulators, Docker | [modules/dev.md](modules/dev.md) | `items dev` |

- **Targeted request** ("ai", "my Mac is slow", "uninstall…"): go straight to the module.
- **Nothing specified: checkup.** Run `overview`, `items`, `apps`, `large`, `startup` and `perf` in parallel, in a single message. Give the free space, say whether it is urgent, then a table: module, finding, realistic gain. Point out large `overview` folders that nothing explains. Then ask which module to start with. If there is plenty of space and nothing is slow, say so: doing nothing is a good answer.
- **Audit in progress** in the state above: sum it up in one sentence and continue. Commands hide what is to be kept and mark `[decided: remove]`, `[to review]` and `[INTERRUPTED]`. Handle the interrupted item first.

## Permanent rules

1. **The engine is the only way to delete.** Never write `rm`, `find -delete`, `sudo`, `launchctl bootout`, `brew uninstall`, `docker prune` or an equivalent in its place. If it refuses an item, do not try to work around it: explain why and give the steps to follow in the Finder or the application (`open -R <path>` shows the item).
2. **Approval covers one exact plan.** "Clean everything" allows preparing a plan, not running it. First show what goes, the gain and the loss. If the plan changes, ask again.
3. **Nothing leaves the machine.** No web search, connector, published artifact or report file with this data. To identify an unknown application, ask the user.
4. **Metadata only.** Do not open or list the contents of Documents, Desktop, Downloads, Pictures, projects, Mail or Messages. The engine gives totals without file names; keep to that level of detail.
5. **No administrator rights.** Whatever needs them, the user does it in the Finder, System Settings or Terminal.
6. **An unknown date does not mean "never used".** Say it as it is.
7. **Purgeable is not recoverable.** macOS frees that space by itself; never count it as a gain.

## The engine

`"${CLAUDE_SKILL_DIR}/scripts/maccare.py" <command>`: write this exact form, one command per call, without pipes or redirections, to avoid needless permission prompts.

| Command | Effect |
| :- | :- |
| `status` | where the audit stands |
| `overview` | volumes, purgeable space, snapshots, folders of 1 GB and up (≈ 20 s) |
| `items [cleanup\|ai\|dev]` | cleanable items, all of them or one module's (≈ 5 to 15 s) |
| `apps` | applications: size, last opened, related commands and services (≈ 10 s) |
| `startup` | loaded third-party services and launch files; `--all` reads the full registry, with authorization |
| `perf` | memory, processor, swap, uptime |
| `large` | personal files of 100 MB and up, as totals; `--reveal '~/Folder'` selects them in the Finder |
| `decide keep\|remove\|later <id>…` | remembers a decision |
| `plan <id>…` | simulation: exact paths, exclusions, gain, token. Deletes nothing |
| `apply --token <token> <id>…` | runs that plan, then measures the space gained |
| `reset` | forgets decisions and history |

Put each identifier in single quotes: `'app:com.example.app'`.

## Decide, plan, run

Same flow for every module, one group at a time, from the largest gain to the smallest.

1. **Decide.** AskUserQuestion (`multiSelect`, 4 options at most per question) for short choices, a numbered table and an open question for long lists. Each option states the size and what is lost. Save each answer right away with `decide`: that is what makes it possible to resume after an interruption.
2. **Plan.** `plan` with the accepted items. Show the items, the exclusions, the loss, the immediate gain and the gain waiting in the Trash. Ask for approval.
3. **Run.** `apply` with the token and the identifiers printed by `plan`. Claude Code then shows its own confirmation: this is intended. A refusal is a decision, do not insist. "The situation has changed": make a new plan and have it approved again.
4. **Measure.** Compare the estimate, the volume deleted and the space actually gained; explain any gap (Trash not emptied, snapshots, APFS clones, activity of other programs). Report every error. Offer the next group or module, or finish with the total and what is left to do by hand.

Deletion method:

- Regenerable catalog items: the tool's native command, otherwise direct deletion. Permanent, immediate gain.
- Everything else: Trash. Reversible, but the space only comes back once the Trash is emptied. The user empties it, in the Finder, after checking what it already contains.
- Simulators, runtimes, Homebrew casks: native command, permanent. Say so beforehand.

For special cases (access rights, Docker, Ollama, Python, MAMP, backups, snapshots, "System" space), how reliable the indicators are, or adding a catalog entry, read [references/guide.md](references/guide.md).
