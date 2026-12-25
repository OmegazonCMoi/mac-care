# Large files

Measure: `large`. It gives, per folder and extension, the count, the total and the oldest date, without any name.

1. Comment on the groups that matter: videos on the Desktop, `.dmg` installers and `.zip` archives in Downloads that have already been used, old exports.
2. Ask which folder to look at, then run `large --reveal '~/Desktop'`: the Finder opens with the 20 largest files of that folder already selected.
3. The user sorts them in the Finder: Trash (Cmd+Delete), external drive, or nothing. The engine never deletes a personal file.
4. Run `large` again to measure. The space only comes back once the Trash is emptied.

- Do not ask for the names. Anyone who wants a written list runs `large --names` in Terminal.
- In `~/Developer`, `.rlib`, `.rmeta` or extensionless files are often build products: the project's own tool cleans them (`cargo clean`), not a manual deletion.
- Not seen: `~/Library`, hidden folders, the inside of Photos, Music or Final Cut libraries (to be sorted in their app), and whatever Spotlight does not index.
