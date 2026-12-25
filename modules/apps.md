# Unused applications

Measure: `apps`.

1. Table: name, size, last opened, purpose, your opinion. Highlight large apps that are rarely opened; do not go through the small recent ones.
2. An unknown date is not a sign of neglect: it is common after an update, and normal for a Safari extension, which is used without being opened. Ask.
3. Point out the links before proposing: provided command, background service, build tools.
4. Ask whether the settings go too: `appdata:<bundle>` is added to `app:<bundle>`, never alone. Without it, the app can be reinstalled just as it was.
5. If the app has an `agent:<name>` service in `startup`, propose it in the same plan.

- App from the App Store or owned by root: `open -R '/Applications/X.app'`, then the user moves it to the Trash; the Finder asks for the password.
- App with its own uninstaller (Adobe, Microsoft, antivirus, VPN, MAMP): recommend it, since it also removes the services the engine cannot touch.
- After an uninstall, `items cleanup` shows the remaining leftovers.
