# Performance

Measure: `perf`. It is a snapshot: if the user describes a slowdown, ask to run it again while it is happening. Start with the cause, not with the maintenance tasks.

| Finding | Meaning | Advice |
| :- | :- | :- |
| Several GB of swap, little memory available | too many apps open for the memory | quit the largest ones, tabs included; restart after several days |
| One app above 100% processor for a long time | ongoing task or stuck app | ask what it is doing, quit it and reopen it |
| `mds`, `mds_stores`, `spotlightknowledged` active | Spotlight indexing | wait, especially after an update or a large copy |
| High `WindowServer` | displays, transparency, animations, animated wallpapers | close windows, try without an animated wallpaper |
| "Thermal" line | the Mac is throttling | ventilation, charging, heavy task |
| Less than 10% of the disk free | macOS runs short of room for swap | `ai`, `dev`, `large-files` modules |
| Many third-party services | | `startup` module |

High swap with plenty of memory available: trace of a past peak, not a problem in itself. Never quit an app on the user's behalf.

## Maintenance tasks

None of them speeds up a healthy Mac; each one repairs a specific problem. Propose one only if the symptom is there. The commands ask for a password: the user runs them in Terminal, not here.

| CleanMyMac task | Useful if | How |
| :- | :- | :- |
| Flush DNS Cache | a site stops responding after a change of DNS, VPN or server | `sudo dscacheutil -flushcache; sudo killall -HUP mDNSResponder` |
| Free Up Purgeable Space | never | macOS frees it by itself; forcing it brings nothing lasting |
| Reindex Spotlight | search does not find files that exist | `sudo mdutil -E /`. The Mac is slower while reindexing |
| Repair Disk Permissions | permission errors in one's own home folder | `sudo diskutil resetUserPermissions / $(id -u)` |
| Speed Up Mail | missing messages or broken search in Mail | Mail > Mailbox > Rebuild, one mailbox at a time |
