# AI tool junk

Measure: `items ai`. Present the results by tool: Claude Code, Codex, Cursor, local models.

- **Claude Code sessions** (`claude-tmp:`). Working folders left in `/private/tmp`. Often the largest item, but a session may have left a result there that was never copied elsewhere. Give the size and date, and offer `open <folder>` so the user can look in the Finder. Do not list its contents.
  - Excluded: every session modified since the oldest Claude session still running was opened, including this one. To free them, close the other sessions, then make a new plan.
  - macOS also empties `/private/tmp` on restart: if the user plans to restart, there is nothing to do except save what matters.
- **Old versions** (`codex-old`, `codex-daemon-old`, `cursor-agent-old`, `claude-old`). The newest one and the one the command launches are excluded. Lasting gain, recommend it.
- **Caches** (`cursor-cache`, `codex-tmp`). Temporary gain if the tool is used every day. The tool must be quit first.
- **Models** (Whisper, Hugging Face, PyTorch, LM Studio). Ask which ones are still used: downloading them again takes long. Ollama is managed with `ollama list`, then the user runs `ollama rm <model>`.
- **Information** (`claude-data`, `cursor-user`). Conversations and settings, not junk. Claude Code history is purged automatically according to `cleanupPeriodDays`.

An AI tool missing from the catalog but visible in `overview` (hidden folder in the home folder): give its size, ask whether it is still used, and do not make up what its subfolders contain.
