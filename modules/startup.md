# Login and background items

Measure: `startup`. It shows the third-party services loaded in the session and the launch files, without prompting for anything.

**Full list.** Apps that open at login are not included. Two ways to see them, the user chooses:
- Look in System Settings: `open "x-apple.systempreferences:com.apple.LoginItems-Settings.extension"`.
- `startup --all`, which reads the macOS registry. Warn beforehand: macOS may show a Touch ID or password request, which the user answers. Do not run it without their approval.

**Sort.** Table: name, developer, what it is for, your opinion. Group the services of the same developer. What is at stake is memory and login time, not disk space: cross-check with `perf` to tell what really weighs.

**Act**, from the cleanest to the most drastic:
1. System Settings > General > Login Items & Extensions: the user turns the switch off. Preferred: reversible, and the app cannot turn it back on by itself.
2. The "open at login" option in the app itself.
3. `PROGRAM MISSING`: left by an uninstalled app. Propose `agent:<name>` in a plan; the file goes to the Trash and the service is gone at the next login.
4. `sysagent:` and `sysdaemon:` belong to root: switch in System Settings, or the app's uninstaller.

Do not advise turning something off without explaining the consequence: automatic updates, VPN, backup, antivirus, audio or printer drivers.
