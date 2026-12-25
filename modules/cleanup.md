# Basic cleanup

Measure: `items cleanup`.

| What CleanMyMac shows | Here |
| :- | :- |
| User Cache Files | `cache:<name>`, to decide app by app. Development tool caches are in the `dev` module. |
| User Log Files | `user-logs`, only those older than 30 days: recent ones help to understand a crash. |
| System Cache / System Log Files | Shown for information. They belong to root, macOS rotates them, the gain is negligible. |
| Language Files | Never. Removing languages breaks the app's signature, for a few hundred KB. |

- **Caches.** The gain is temporary for an app used every day: its cache fills up again and it is slower in the meantime. Recommend those that are large or have no matching application. `BLOCKED: open files`: the user quits the app, then make a new plan. Clearing a browser's cache may require signing in again.
- **Leftovers** (`leftover:`). The match is guessed from the name: ask before concluding. Watch out for data written by the user's own tools, games or projects.
- **Trash, backups, virtual machines**: information only, explain where to act.
