#!/usr/bin/python3 -I
"""mac-care: controlled macOS maintenance (storage, AI tools, apps, startup, performance).

Read-only: status, overview, items, apps, startup, perf, large, plan.
Writes local state: decide, reset.
Deletes: apply, and only with the token of a recent, unchanged plan.

No network access, no sudo, no shell. Only reads metadata (names, sizes, dates),
never document contents. The local state holds no path and no application name.
"""
import argparse
import datetime as dt
import fcntl
import glob
import hashlib
import hmac
import json
import os
import plistlib
import pwd
import re
import secrets
import shutil
import subprocess
import sys
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

HOME = pwd.getpwuid(os.getuid()).pw_dir  # not $HOME, which can be hijacked
STATE_DIR = os.path.join(HOME, ".local/state/mac-care")
CATALOG = json.loads((Path(__file__).resolve().parent / "catalog.json").read_text())
APP_DIRS = ["/Applications", "~/Applications"]
GROUPS = {"cleanup": {"caches", "logs", "leftovers", "system"}, "ai": {"ai"},
          "dev": {"dev", "xcode", "simulators", "docker"}}
BUDGET = 50  # seconds of measuring per command; the rest is reported as not measured
TOKEN_TTL = 1800
DECISION_TTL = 180  # days: habits change, so ask again
ENV = {**os.environ, "HOMEBREW_NO_AUTO_UPDATE": "1", "HOMEBREW_NO_ANALYTICS": "1", "HOMEBREW_NO_ENV_HINTS": "1",
       "NO_UPDATE_NOTIFIER": "1", "DO_NOT_TRACK": "1", "GOTOOLCHAIN": "local", "GOPROXY": "off"}

# --- Guardrails: only these locations can be deleted, whatever the catalog says. ---
# Trailing "/": only what is inside, never the folder itself.
ALLOWED = [
    "~/Library/Caches/", "~/Library/Logs/", "~/Library/Application Support/", "~/Library/Containers/",
    "~/Library/Group Containers/", "~/Library/HTTPStorages/", "~/Library/WebKit/", "~/Library/Preferences/",
    "~/Library/Saved Application State/", "~/Library/pnpm/store", "~/Library/iTunes/iPhone Software Updates",
    "~/Library/iTunes/iPad Software Updates", "~/Library/Developer/Xcode/DerivedData/",
    "~/Library/Developer/Xcode/Archives/", "~/Library/Developer/Xcode/iOS DeviceSupport/",
    "~/Library/Developer/Xcode/watchOS DeviceSupport/", "~/Library/Developer/Xcode/tvOS DeviceSupport/",
    "~/Library/Developer/Xcode/visionOS DeviceSupport/", "~/Library/Developer/Xcode/UserData/Previews",
    "~/Library/Developer/CoreSimulator/Devices/", "~/Library/Android/sdk/", "~/.android/avd/",
    "~/.npm/", "~/.cache/", "~/.local/share/pnpm/store", "~/.yarn/berry/cache", "~/.bun/install/cache",
    "~/.composer/cache", "~/.cargo/registry/", "~/go/pkg/mod", "~/.gradle/caches", "~/.nuget/packages",
    "~/.m2/repository", "~/.lmstudio/models/", "~/.nvm/versions/node/", "~/.local/share/fnm/node-versions/",
    "~/.volta/tools/image/node/", "~/.pyenv/versions/", "~/.local/share/uv/python/", "~/.rbenv/versions/",
    "~/.rustup/toolchains/", "~/.sdkman/candidates/", "~/.local/share/mise/installs/",
    "/Applications/", "~/Applications/", "~/Library/LaunchAgents/", "~/.codex/cache", "~/.codex/.tmp",
    "~/.codex/packages/standalone/releases/", "~/.codex/packages/app-server-daemon/releases/",
    "~/.local/share/cursor-agent/versions/", "~/.local/share/claude/versions/", "/private/tmp/claude-{uid}/s/",
]
SENSITIVE = re.compile(
    r"(?<![a-z])tokens?(?![a-z])|credential|keychain|passw|secret|wallet|1password|bitwarden|keepass|dashlane|"
    r"lastpass|authenticat|gnupg|postgres|mysql|mariadb|mongo|redis|dbngin|backup|icloud|clouddocs|mobilesync", re.I)
APPLE = re.compile(r"(^|\.)com\.apple(\.|$)", re.I)
APPLE_NAMES = {
    "addressbook", "animoji", "callhistorydb", "callhistorytransactions", "cloudkit", "crashreporter",
    "differentialprivacy", "diskimages", "facetime", "familycircle", "fileprovider", "gamekit", "geoservices",
    "icdd", "knowledge", "locationaccessstored", "networkserviceproxy", "sesstorage", "stalefiles",
}


@dataclass
class Item:
    id: str
    cat: str
    level: str  # safe: regenerable · ask: depends on habits · info: never deleted by the engine
    title: str
    what: str = ""
    loss: str = ""
    paths: list = field(default_factory=list)
    cmd: list = None
    quit: list = field(default_factory=list)
    upto: bool = False
    size: int = None
    note: str = ""
    blocked: list = field(default_factory=list)  # [(path or "", reason)]

    @property
    def method(self):
        return "native command" if self.cmd else "direct delete" if self.level == "safe" else "Trash"


def die(msg):
    sys.exit("Refused: " + msg)


def full(p):
    p = p.replace("{uid}", str(os.getuid()))
    return HOME + p[1:] if p.startswith("~/") else p


def short(p):
    return "~" + p[len(HOME):] if p == HOME or p.startswith(HOME + "/") else p


def fmt(n):
    if n is None:
        return "not measured"
    for unit, div in (("GB", 1e9), ("MB", 1e6)):
        if abs(n) >= div:
            return f"{n / div:.1f} {unit}"
    return f"{n / 1e3:.0f} KB"


def sh(cmd, timeout=30):
    """Standard output of a command, without a shell; empty string if it fails."""
    try:
        return subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=timeout,
                              stdin=subprocess.DEVNULL, env=ENV).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""


def free():
    s = os.statvfs(HOME)
    return s.f_bavail * s.f_frsize


def du(jobs, budget=BUDGET):
    """Measure [(path, depth)] in parallel, in blocks actually allocated.

    Returns ({path: bytes}, {partial or unmeasured paths}).
    """
    end, sizes, partial = time.monotonic() + budget, {}, set()

    def one(job):
        path, depth = job
        left = end - time.monotonic()
        if left <= 0:
            return path, "", True
        try:
            r = subprocess.run(["/usr/bin/du", "-xk", "-d", str(depth), path], capture_output=True, text=True,
                               errors="replace", timeout=left)
            return path, r.stdout, bool(r.stderr)
        except subprocess.TimeoutExpired:
            return path, "", True

    with ThreadPoolExecutor(min(8, os.cpu_count() or 4)) as pool:
        for path, out, bad in pool.map(one, jobs):
            for line in out.splitlines():
                kb, _, p = line.partition("\t")
                if kb.isdigit():
                    sizes[p] = int(kb) * 1024
            if bad:
                partial.add(path)
    return sizes, partial


# --- Local state: decisions and totals, no inventory. ---

@contextmanager
def state(write=False):
    """Locked state; any write opens the audit if it was not open yet."""
    begin = write
    os.makedirs(STATE_DIR, mode=0o700, exist_ok=True)
    path = os.path.join(STATE_DIR, "state.json")
    with open(os.path.join(STATE_DIR, "lock"), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            with open(path) as f:
                s = json.load(f)
        except FileNotFoundError:
            s = {"salt": secrets.token_hex(16), "started": None, "decisions": {}, "runs": [], "in_progress": None}
            write = True
        except ValueError:
            die(f"unreadable state ({short(path)}). Run 'reset' to start over.")
        if begin and not s["started"]:
            s["started"] = dt.date.today().isoformat()
        yield s
        if write:
            tmp = path + ".tmp"
            with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
                json.dump(s, f, indent=1)
            os.replace(tmp, path)


def key(item_id, salt):
    """Generic catalog ids in clear text; everything else (apps, folders) as a salted hash."""
    if any(c["id"] == item_id for c in CATALOG):
        return item_id
    return "#" + hmac.new(salt.encode(), item_id.encode(), hashlib.sha256).hexdigest()[:20]


def decision(s, item_id):
    d = s["decisions"].get(key(item_id, s["salt"]))
    if d and (dt.date.today() - dt.date.fromisoformat(d["at"])).days <= DECISION_TTL:
        return d["d"]
    return None


# --- Guardrails ---

def mounts():
    return re.findall(r" on (/.*?) \(", sh(["/sbin/mount"]))


def allowed(p):
    return any(p == full(a) or p.startswith(full(a).rstrip("/") + "/") for a in ALLOWED)


def refusal(p, mounted=None):
    """Reason never to delete `p`, or None. Last line of defense, independent of the catalog."""
    if not os.path.isabs(p) or os.path.normpath(p) != p:
        return "non-canonical path"
    if not os.path.lexists(p):
        return "no longer exists"
    if os.path.realpath(p) != p:
        return "goes through a symbolic link"
    if not allowed(p):
        return "outside the allowed locations"
    parts = short(p).split("/")
    if any(SENSITIVE.search(c) for c in parts):
        return "may contain secrets, a database or a backup"
    if p.startswith(HOME + "/Library/") and any(APPLE.search(c) or c.lower() in APPLE_NAMES for c in parts[2:4]):
        return "data managed by macOS"
    st = os.lstat(p)
    if st.st_uid != os.getuid():
        return "owned by root: use the Finder (administrator password)"
    if st.st_dev != os.stat(HOME).st_dev:
        return "on another volume"
    if any(m == p or m.startswith(p + "/") for m in (mounts() if mounted is None else mounted)):
        return "contains a mounted volume"
    return None


def has_git(p):
    return bool(sh(["/usr/bin/find", p, "-maxdepth", "5", "-name", ".git", "-print", "-quit"]).strip())


def usage():
    """(open files, command lines, process names); fails rather than assuming "not in use"."""
    files = [x[1:] for x in sh(["/usr/sbin/lsof", "-nPw", "-u", str(os.getuid()), "-Fn"]).splitlines()
             if x.startswith("n/")]
    args = sh(["/bin/ps", "-axww", "-o", "args="]).splitlines()
    names = {os.path.basename(x) for x in sh(["/bin/ps", "-axww", "-o", "comm="]).splitlines()}
    if not files or not args or not names:
        die("cannot check which files are in use.")
    return files, args, names


def claude_since(names):
    """Start of the oldest open Claude session: 0 when in doubt, infinity if there is none."""
    starts = []
    for f in glob.glob(HOME + "/.claude/sessions/*.json"):
        try:
            s = json.loads(Path(f).read_text())
            if sh(["/bin/ps", "-o", "pid=", "-p", str(int(s["pid"]))]).strip():
                starts.append(s["startedAt"] / 1000)
        except (OSError, ValueError, KeyError, TypeError):
            return 0
    return min(starts, default=0 if "claude" in names else float("inf"))


def guard(items):
    """Fill in `blocked` for each item."""
    files, args, names = usage()
    mounted = mounts()
    since = claude_since(names)
    for it in items:
        if it.level == "info":
            it.blocked.append(("", "information only, the engine never touches it"))
            continue
        running = names & set(it.quit)
        if running:
            it.blocked.append(("", f"quit {', '.join(sorted(running))} first"))
        for p in it.paths:
            why = refusal(p, mounted)
            if not why and any(f == p or f.startswith(p + "/") for f in files):
                why = "open files: quit the application first"
            if not why and any(p + "/" in a or a.endswith(p) for a in args):
                why = "currently running"
            if not why and it.id.split(":")[0] in ("cache", "leftover", "appdata") and has_git(p):
                why = "contains a Git repository"
            if not why and it.id.startswith("claude-tmp:") and newest(p) >= since:
                why = "Claude session may still be open"
            if why:
                it.blocked.append((p, why))


def live(it):
    """Paths that can really be deleted. A native command acts on everything: a single block stops it."""
    bad = {p for p, _ in it.blocked}
    if "" in bad or (it.cmd and bad):
        return []
    return [p for p in it.paths if p not in bad]


def actionable(it):
    return bool(live(it)) or bool(it.cmd and not it.paths and not it.blocked)


# --- Detection ---

def newest(p):
    last = os.lstat(p).st_mtime
    for d, _, fs in os.walk(p):
        for f in fs:
            try:
                last = max(last, os.lstat(os.path.join(d, f)).st_mtime)
            except FileNotFoundError:
                pass  # deleted while walking
    return last


def old_versions(paths):
    """Replaced versions: neither the newest in their folder nor the target of a link (command or `current`)."""
    links = glob.glob(HOME + "/.local/bin/*") + [os.path.dirname(os.path.dirname(p)) + "/current" for p in paths]
    used = [os.path.realpath(x) for x in links if os.path.islink(x)]
    latest = {}
    for p in paths:
        d = os.path.dirname(p)
        latest[d] = max(latest.get(d, p), p, key=lambda x: os.lstat(x).st_mtime)
    return [p for p in paths if p not in latest.values() and not any(u == p or u.startswith(p + "/") for u in used)]


def plist(p):
    try:
        with open(p, "rb") as f:
            return plistlib.load(f)
    except (OSError, ValueError, plistlib.InvalidFileException):
        return {}


def archive_note(p):
    info = plist(p + "/Info.plist")
    app = info.get("ApplicationProperties", {})
    return (f" · version {app.get('CFBundleShortVersionString', '?')} ({app.get('CFBundleVersion', '?')}) · "
            + ("DISTRIBUTED by Xcode" if info.get("Distributions") else "no distribution recorded by Xcode"))


def catalog_items():
    out = []
    for c in CATALOG:
        paths = [p for g in c["paths"] for p in sorted(glob.glob(full(g))) if not os.path.islink(p)]
        if "older_days" in c:
            limit = time.time() - c["older_days"] * 86400
            paths = [p for p in paths if not refusal(p, []) and newest(p) < limit]
        if c.get("old_versions"):
            paths = old_versions(paths)
        cmd = c.get("cmd")
        if cmd and not shutil.which(cmd[0]):
            if c.get("cmd_only"):
                continue
            cmd = None  # tool uninstalled, cache left behind: direct delete
        base = dict(cat=c["cat"], level=c["level"], what=c["what"], loss=c["loss"], cmd=cmd,
                    quit=c.get("quit", []), upto=c.get("upto", False))
        if c.get("split"):
            for p in paths:
                tail = "/".join(p.split("/")[-2:])
                day = dt.date.fromtimestamp(os.lstat(p).st_mtime)
                out.append(Item(id=f"{c['id']}:{tail}", title=f"{c['title']} {os.path.basename(p)}", paths=[p],
                                note=f"modified {day}" + (archive_note(p) if p.endswith(".xcarchive") else ""),
                                **base))
        elif paths:
            out.append(Item(id=c["id"], title=c["title"], paths=paths, **base))
    return out


def simulator_items():
    if not os.path.isdir(HOME + "/Library/Developer/CoreSimulator/Devices"):
        return []  # keeps xcrun from offering to install Xcode
    out, small = [], []
    try:
        devices = json.loads(sh(["/usr/bin/xcrun", "simctl", "list", "devices", "-j"]) or "{}").get("devices", {})
        runtimes = json.loads(sh(["/usr/bin/xcrun", "simctl", "runtime", "list", "-j"]) or "{}")
    except ValueError:
        return []
    for rt, devs in devices.items():
        for d in devs:
            path = f"{HOME}/Library/Developer/CoreSimulator/Devices/{d['udid']}"
            gone = not d.get("isAvailable")
            if gone and d.get("dataPathSize", 0) < 100e6:
                small.append((d["udid"], path))
                continue
            it = Item(id="sim:" + d["udid"], cat="simulators", level="ask", paths=[path],
                      title=f"{d['name']} simulator ({rt.split('SimRuntime.')[-1]})",
                      what="Simulated device, with the apps and data installed in it.",
                      loss="This simulator's data; the device can be recreated in Xcode.",
                      cmd=["/usr/bin/xcrun", "simctl", "delete", d["udid"]],
                      note=f"last used {str(plist(path + '/device.plist').get('lastUsedAt', 'unknown'))[:10]}"
                           + (" · runtime missing, unusable as is" if gone else ""))
            if d.get("state") != "Shutdown":
                it.blocked.append(("", "simulator is booted"))
            out.append(it)
    if small:
        out.append(Item(id="sim-orphans", cat="simulators", level="ask", paths=[p for _, p in small],
                        title=f"{len(small)} empty simulators without a runtime",
                        what="Simulated devices whose iOS version is no longer installed.",
                        loss="No significant data; can be recreated if the runtime is reinstalled.",
                        cmd=["/usr/bin/xcrun", "simctl", "delete"] + [u for u, _ in small]))
    for rid, r in runtimes.items():
        if r.get("deletable"):
            out.append(Item(id="simruntime:" + rid, cat="simulators", level="ask", size=r.get("sizeBytes"),
                            title=f"Runtime {r.get('platformIdentifier', '').split('.')[-1]} {r.get('version', '')}"
                                  f" ({r.get('build', '')})",
                            what="Complete system used by the simulators of this version.",
                            loss="Its simulators become unusable; several GB to download again.",
                            cmd=["/usr/bin/xcrun", "simctl", "runtime", "delete", rid],
                            note=f"last used {r.get('lastUsedAt', 'unknown')[:10]}"))
    return out


def installed_apps():
    """[{path, bid, name, version}] of third-party or removable apps, without those in /System."""
    out = []
    for d in APP_DIRS:
        for p in sorted(glob.glob(full(d) + "/*.app") + glob.glob(full(d) + "/*/*.app")):
            if os.path.islink(p) or os.path.realpath(p).startswith("/System/"):
                continue
            info = plist(p + "/Contents/Info.plist")
            name = os.path.basename(p)[:-4]
            out.append({"path": p, "name": name, "bid": str(info.get("CFBundleIdentifier") or name),
                        "version": str(info.get("CFBundleShortVersionString") or "?")})
    return out


def norm(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())


def owned(entry, apps):
    """True if `entry` relates to an installed app, vendor or tool. When in doubt: true."""
    n = re.sub(r"^([A-Z0-9]{10}|group)\.", "", entry).lower()
    k = norm(n)
    for a in apps:
        b, name = a["bid"].lower(), norm(a["name"])
        if n == b or n.startswith(b + ".") or b.startswith(n + "."):
            return True
        if n.count(".") >= 2 and n.split(".")[:2] == b.split(".")[:2]:
            return True
        if len(name) >= 3 and (name in k or (len(k) >= 3 and k in name)):
            return True
        if any(len(c) >= 4 and (c in k or k in c) for c in map(norm, b.split(".")[1:]) if len(k) >= 4):
            return True
    return bool(shutil.which(n) or shutil.which(k))


def residue_items(apps):
    """Caches outside the catalog, and data whose application seems to be gone."""
    system = [{"bid": "com.apple." + os.path.basename(p)[:-4], "name": os.path.basename(p)[:-4]}
              for p in glob.glob("/System/Applications/*.app") + glob.glob("/System/Applications/*/*.app")]
    known = [full(g).split("*")[0].rstrip("/") for c in CATALOG for g in c["paths"]]
    out, lib = [], HOME + "/Library/"
    for folder in ("Caches", "Application Support", "Containers", "Group Containers", "HTTPStorages", "WebKit"):
        try:
            entries = sorted(os.listdir(lib + folder))
        except OSError:
            continue  # access denied by macOS: reported by overview
        for e in entries:
            p = f"{lib}{folder}/{e}"
            if any(k == p or k.startswith(p + "/") for k in known) or refusal(p, []):
                continue
            has_owner = owned(e, apps + system)
            if folder == "Caches":
                out.append(Item(id="cache:" + e, cat="caches", level="ask", title=f"{e} cache", paths=[p],
                                what="Application cache, not in the catalog.",
                                loss="Recreated by the application, which may be slower or need to sign in again.",
                                note="" if has_owner else "no matching application found"))
            elif not has_owner:
                out.append(Item(id=f"leftover:{folder}/{e}", cat="leftovers", level="ask", title=f"{folder}/{e}",
                                paths=[p], what="No matching application found (guessed from the name).",
                                loss="Settings and data of this application, if it is still in use."))
    return out


def app_items(apps, details=True):
    casks = {}
    for link in glob.glob("/opt/homebrew/Caskroom/*/*/*.app") + glob.glob("/usr/local/Caskroom/*/*/*.app"):
        casks[os.path.basename(link)] = link.split("/Caskroom/")[1].split("/")[0]
    bins = [(b, os.path.realpath(b)) for d in ("/opt/homebrew/bin", "/usr/local/bin", HOME + "/.local/bin")
            for b in glob.glob(d + "/*") if os.path.islink(b)]
    agents = {}
    for f in glob.glob(HOME + "/Library/LaunchAgents/*.plist") + glob.glob("/Library/Launch*/*.plist"):
        try:
            agents[os.path.basename(f)] = Path(f).read_bytes()
        except OSError:
            pass
    devdir = sh(["/usr/bin/xcode-select", "-p"]).strip() if details else ""

    def build(a):
        p, bid = a["path"], a["bid"]
        parent = os.path.dirname(p)
        if parent not in map(full, APP_DIRS) and os.path.basename(parent) != "Utilities":
            return Item(id="appdir:" + os.path.basename(parent), cat="apps", level="info", paths=[parent],
                        title=os.path.basename(parent), what="Composite application folder.",
                        loss="May contain data (MAMP: databases and sites). Use its own uninstaller.")
        cask = casks.get(os.path.basename(p))
        it = Item(id="app:" + bid, cat="apps", level="ask", title=f"{a['name']} {a['version']}", paths=[p],
                  what="Application.", loss="The application; its data stays unless 'appdata:' is added.",
                  cmd=["brew", "uninstall", "--cask", cask] if cask else None)
        if details:
            notes = []
            try:
                m = plistlib.loads(subprocess.run(
                    ["/usr/bin/mdls", "-name", "kMDItemLastUsedDate", "-name", "kMDItemUseCount", "-plist", "-", p],
                    capture_output=True, timeout=10).stdout)
                m = m[0] if isinstance(m, list) else m
            except (OSError, ValueError, plistlib.InvalidFileException, subprocess.TimeoutExpired, IndexError):
                m = {}
            used = m.get("kMDItemLastUsedDate")
            if used:
                notes.append(f"opened {used:%Y-%m-%d} ({(dt.datetime.utcnow() - used).days} days ago, "
                             f"{m.get('kMDItemUseCount', '?')} launches)")
            else:
                notes.append("last opened: unknown")
                for pref in (f"{HOME}/Library/Preferences/{bid}.plist",
                             f"{HOME}/Library/Containers/{bid}/Data/Library/Preferences/{bid}.plist"):
                    if os.path.exists(pref):
                        notes.append(f"settings modified {dt.date.fromtimestamp(os.stat(pref).st_mtime)}")
                        break
            tools = [os.path.basename(b) for b, t in bins if t.startswith(p + "/")]
            services = [n for n, raw in agents.items() if (p + "/").encode() in raw or bid.encode() in raw]
            if tools:
                notes.append("provides the command " + ", ".join(tools))
            if services:
                notes.append("background service " + ", ".join(services))
            if devdir.startswith(p + "/"):
                notes.append("provides the active build tools (xcode-select)")
            it.note = " · ".join(notes)
        return it

    with ThreadPoolExecutor(8) as pool:
        built = list(pool.map(build, apps))
    return list({(it.id, it.paths[0]): it for it in built}.values())


def appdata_items(apps):
    out = []
    lib = HOME + "/Library/"
    for a in apps:
        b, n = a["bid"], a["name"]
        cand = [f"Caches/{b}", f"Containers/{b}", f"Application Support/{b}", f"Application Support/{n}",
                f"HTTPStorages/{b}", f"WebKit/{b}", f"Saved Application State/{b}.savedState",
                f"Preferences/{b}.plist", f"Logs/{n}"]
        paths = [lib + c for c in cand if os.path.lexists(lib + c)]
        if paths:
            out.append(Item(id="appdata:" + b, cat="apps", level="ask", title=f"{n} data", paths=paths,
                            what="Settings, caches and data tied exactly to this application.",
                            loss="Settings, sessions and content saved in the application."))
    return out


def agent_items():
    """Third-party launchd files: the user's go to the Trash once approved, the system's are only reported."""
    out = []
    for folder, prefix, level in ((HOME + "/Library/LaunchAgents", "agent:", "ask"),
                                  ("/Library/LaunchAgents", "sysagent:", "info"),
                                  ("/Library/LaunchDaemons", "sysdaemon:", "info")):
        for p in sorted(glob.glob(folder + "/*.plist")):
            d, name = plist(p), os.path.basename(p)[:-6]
            prog = str(d.get("Program") or (d.get("ProgramArguments") or ["?"])[0])
            notes = ["PROGRAM MISSING: probably left by an uninstalled app"
                     if prog.startswith("/") and not os.path.exists(prog) else f"runs {short(prog)}"]
            notes += ["at login"] * bool(d.get("RunAtLoad")) + ["kept alive"] * bool(d.get("KeepAlive"))
            if d.get("StartInterval"):
                notes.append(f"every {d['StartInterval'] // 60} min")
            out.append(Item(id=prefix + name, cat="startup", level=level, title=name, paths=[p], note=" · ".join(notes),
                            what="Background service for this account." if level == "ask" else
                            "Service installed for the whole Mac.",
                            loss="It will no longer start at the next login; its app may recreate it."
                            if level == "ask" else "Owned by root: turn it off in System Settings."))
    return out


KINDS = {"app": "opens at login", "login item": "login item", "agent": "agent", "legacy agent": "agent",
         "daemon": "system service", "legacy daemon": "system service", "background tasks": "background tasks"}


def login_items():
    """macOS registry of login and background items: [(status, name, type, developer)].

    sfltool triggers an administrator authorization request: never without the --all option.
    """
    out, mine = {}, False
    for block in re.split(r"(?m)^(?= #\d+:$|\s*Records for UID )", sh(["/usr/bin/sfltool", "dumpbtm"], 90)):
        uid = re.match(r"\s*Records for UID (-?\d+)", block)
        if uid:
            mine = int(uid[1]) in (-2, os.getuid())  # -2: shared by all accounts
            continue
        f = dict(re.findall(r"(?m)^\s+(Name|Developer Name|Type|Disposition|Identifier): (.*)$", block))
        kind = f.get("Type", "").split(" (")[0]
        if not mine or kind not in KINDS:
            continue
        flags = re.split(r"[\[\], ]+", f.get("Disposition", ""))
        status = "off" if "disallowed" in flags else "active" if "enabled" in flags else "inactive"
        ident = f.get("Identifier", "?")
        name = ident.split(".", 1)[-1] if "agent" in kind or "daemon" in kind else f.get("Name", ident)
        out[ident] = (status, name, KINDS[kind], f.get("Developer Name", "(null)").replace("(null)", "unknown developer"))
    return sorted(out.values())


def discover():
    apps = installed_apps()
    return (catalog_items() + simulator_items() + residue_items(apps) + app_items(apps, False) + appdata_items(apps)
            + agent_items())


def measure(items):
    sizes, partial = du([(p, 0) for it in items for p in it.paths])
    for it in items:
        if it.paths:
            known = [sizes[p] for p in it.paths if p in sizes]
            it.size = sum(known) if known else None
            if partial & set(it.paths):
                it.note = (it.note + " · " if it.note else "") + "partial measurement"
    return sizes


def resolve(ids):
    by_id = defaultdict(list)
    for it in discover():
        by_id[it.id].append(it)
    out = []
    for i in dict.fromkeys(ids):
        if not by_id[i]:
            die(f"unknown item: {i}. Run 'items' or 'apps' again.")
        if len(by_id[i]) > 1:
            die(f"{i} matches several items: " + ", ".join(short(x.paths[0]) for x in by_id[i]))
        out += by_id[i]
    for i in ids:
        if i.startswith("appdata:") and "app:" + i[8:] not in ids:
            die(f"{i} only together with app:{i[8:]}: otherwise an installed application loses its data.")
    return out


# --- Commands ---

def cmd_status(_):
    with state() as s:
        if not s["started"]:
            print("No audit recorded: this is a first run.")
            return
        n = defaultdict(int)
        for k, d in s["decisions"].items():
            if (dt.date.today() - dt.date.fromisoformat(d["at"])).days <= DECISION_TTL:
                n[d["d"]] += 1
        print(f"Audit started on {s['started']}: {n['keep']} to keep, {n['remove']} to remove (not done yet), "
              f"{n['later']} to review later.")
        if s["runs"]:
            print(f"{len(s['runs'])} operations, the last one on {s['runs'][-1]['at']}: "
                  f"{fmt(sum(r['freed'] for r in s['runs']))} deleted, "
                  f"{fmt(sum(r['trashed'] for r in s['runs']))} moved to the Trash.")
        if s["in_progress"]:
            print(f"INTERRUPTED while deleting {s['in_progress']}: run 'items' and 'apps' again, "
                  "the item is marked INTERRUPTED there, then make a new plan. If it is no longer listed, it had finished.")


def cmd_overview(_):
    info = plistlib.loads(sh(["/usr/sbin/diskutil", "info", "-plist", "/"]).encode())
    apfs = plistlib.loads(sh(["/usr/sbin/diskutil", "apfs", "list", "-plist"]).encode())
    data_used = 0
    print("VOLUMES")
    for c in apfs["Containers"]:
        if c["CapacityCeiling"] < 1e9:
            continue
        boot = c["ContainerReference"] == info.get("APFSContainerReference")
        print(f"  {c['ContainerReference']}{' (startup disk)' if boot else ''}: {fmt(c['CapacityCeiling'])}, "
              f"{fmt(c['CapacityFree'])} free")
        for v in sorted(c["Volumes"], key=lambda v: -v["CapacityInUse"]):
            if boot and "Data" in v["Roles"]:
                data_used = v["CapacityInUse"]
            if v["CapacityInUse"] > 1e8:
                print(f"    {fmt(v['CapacityInUse']):>10}  {v['Name']} [{', '.join(v['Roles']) or 'no role'}]")
    js = ('ObjC.import("Foundation");var r=$.NSURL.fileURLWithPath("/").resourceValuesForKeysError('
          '["NSURLVolumeAvailableCapacityForImportantUsageKey"],null);'
          'ObjC.deepUnwrap(r).NSURLVolumeAvailableCapacityForImportantUsageKey')
    important = sh(["/usr/bin/osascript", "-l", "JavaScript", "-e", js]).strip()
    print(f"\n  Free right now: {fmt(free())}")
    if important.isdigit():
        print(f"  Purgeable (estimate): {fmt(max(0, int(important) - free()))}. macOS frees it by itself "
              "when it needs to: this is NOT a cleanup gain.")
    snaps = [x for x in sh(["/usr/bin/tmutil", "listlocalsnapshots", "/"]).splitlines() if "com.apple" in x]
    print(f"  Local Time Machine snapshots: {len(snaps)}"
          + (" (they hold on to the space of deleted files until they expire)" if snaps else ""))

    # Personal folders: a single total each, no file name.
    lib, deep = HOME + "/Library", {"Application Support", "Caches", "Containers", "Group Containers"}
    jobs = [(e.path, 0) for e in os.scandir(HOME) if e.is_dir(follow_symlinks=False) and e.name != "Library"]
    try:
        for e in os.scandir(lib):
            if e.is_dir(follow_symlinks=False) and e.name != "Developer":
                jobs.append((e.path, 1 if e.name in deep else 0))
    except OSError:
        pass
    jobs += [(p, 1) for p in glob.glob(lib + "/Developer/*")]
    jobs += [("/Applications", 1), ("/Library", 2), ("/opt", 2), ("/usr/local", 1), ("/private", 2),
             ("/Users/Shared", 0), ("/System/Volumes/Data/System", 2)]
    jobs = [j for j in jobs if os.path.isdir(j[0])]
    sizes, partial = du(jobs)
    print("\nLARGEST CONSUMERS (1 GB and up; a folder includes the subfolders listed)")
    big = {p: n for p, n in sizes.items() if n >= 1e9}
    for p, n in sorted(big.items(), key=lambda x: -x[1]):
        if not any(q.startswith(p + "/") and m > 0.95 * n for q, m in big.items()):  # already told by its subfolder
            print(f"  {fmt(n):>9}  {short(p).replace('/System/Volumes/Data', '')}")
    total = sum(sizes.get(p, 0) for p, _ in jobs)
    print(f"\n  Measured: {fmt(total)} of {fmt(data_used)} used by the Data volume. "
          f"Difference: {fmt(data_used - total)} (protected areas, snapshots, APFS clones, metadata).")
    if partial:
        print(f"  Partial or denied ({len(partial)}): {', '.join(sorted(map(short, partial))[:12])}")
        print("  To measure everything: Full Disk Access for the terminal (see references/guide.md).")


def show(items, minimum):
    with state() as s:
        hidden = 0
        labels = {"safe": "REGENERABLE: can be proposed as a group", "ask": "TO DECIDE: depends on habits",
                  "info": "INFORMATION: the engine never touches these"}
        rows = [(it, decision(s, it.id), key(it.id, s["salt"]) == s["in_progress"]) for it in items]
    for level, label in labels.items():
        group = [r for r in rows if r[0].level == level and ((r[0].size or 0) >= minimum or r[2])]
        hidden += sum(d == "keep" for _, d, _ in group)
        group = sorted((r for r in group if r[1] != "keep"), key=lambda r: -(r[0].size or 0))
        if not group:
            continue
        print(f"\n{label} — {fmt(sum(r[0].size or 0 for r in group))}")
        said = set()  # an explanation shared by several items is given only once
        for it, d, broken in group:
            tags = {"remove": " [decided: remove]", "later": " [to review]"}.get(d, "")
            print(f"  {'≤ ' if it.upto else ''}{fmt(it.size)}  {it.title}{tags}{' [INTERRUPTED]' if broken else ''}"
                  f"\n      id: {it.id}" + (f"\n      {it.note}" if it.note else ""))
            if (it.cat != "apps" or it.level == "info") and it.what not in said:
                said.add(it.what)
                print(f"      {it.what} Loss: {it.loss}")
            for reason in dict.fromkeys(w for _, w in it.blocked if it.level != "info"):
                n = sum(w == reason for _, w in it.blocked)
                print(f"      BLOCKED{f' ({n} of {len(it.paths)})' if len(it.paths) > 1 else ''}: {reason}")
    if hidden:
        print(f"\n{hidden} items hidden: already decided 'keep'.")


def cmd_items(a):
    with state(write=True):
        pass
    items = catalog_items() + simulator_items() + residue_items(installed_apps())
    if a.group:
        items = [i for i in items if i.cat in GROUPS[a.group]]
    measure(items)
    with state() as s:
        items = [i for i in items if (i.size or 0) >= 20e6 or key(i.id, s["salt"]) == s["in_progress"]]
    guard(items)
    show(items, 20e6)


def cmd_apps(_):
    with state(write=True):
        pass
    items = app_items(installed_apps())
    measure(items)
    guard(items)
    show(items, 0)


def cmd_startup(a):
    with state(write=True):
        pass
    rows = login_items() if a.all else []
    if a.all:
        print("MACOS REGISTRY" if rows else "Registry not read: authorization denied or timed out.")
    else:
        print("LOADED IN THIS SESSION (Apple excluded)")
        for line in sh(["/bin/launchctl", "list"]).splitlines()[1:]:
            pid, _, label = line.split("\t")
            if not label.startswith(("com.apple.", "application.", "com.openssh.")):
                print(f"    {label} — {'waiting' if pid == '-' else 'running'}")
        print("  Apps that open at login are not listed here. 'startup --all' reads the full registry: macOS may "
              "then ask for Touch ID or the password.")
    for status, label in (("active", "Active"), ("off", "Already turned off in System Settings")):
        found = [r for r in rows if r[0] == status]
        if found:
            print(f"\n  {label} ({len(found)})")
        for _, name, kind, dev in found:
            print(f"    {name} — {kind}, {dev}")
    items = agent_items()
    measure(items)
    guard(items)
    show(items, 0)


def cmd_perf(_):
    """What is slowing the Mac down right now. Changes nothing."""
    def ask(name):
        return sh(["/usr/sbin/sysctl", "-n", name])
    boot, swap = re.search(r"sec = (\d+)", ask("kern.boottime")), re.search(r"used = (\d+)", ask("vm.swapusage"))
    left = re.search(r"free percentage: (\d+)", sh(["/usr/bin/memory_pressure", "-Q"]))
    disk = os.statvfs(HOME)
    print("STATUS")
    print(f"  Up for {(time.time() - int(boot[1])) / 86400:.1f} days" if boot else "  Startup time: unknown")
    print(f"  Load average (15 min): {os.getloadavg()[2]:.1f} for {os.cpu_count()} cores")
    print(f"  Memory: {int(ask('hw.memsize') or 0) / 2**30:.0f} GB, {left[1] if left else '?'}% available · "
          f"swap used: {fmt(int(swap[1]) * 2**20) if swap else 'unknown'}")
    print(f"  Disk: {fmt(free())} free ({100 * free() / (disk.f_blocks * disk.f_frsize):.0f}%)")
    for line in sh(["/usr/bin/pmset", "-g", "therm"]).splitlines():
        if line.strip() and not line.startswith("Note: No"):
            print("  Thermal: " + line.strip())
    print(f"  Spotlight: {'on' if 'enabled' in sh(['/usr/bin/mdutil', '-s', '/']) else 'off or unknown'}")
    mem, cpu = defaultdict(int), defaultdict(float)
    for line in sh(["/bin/ps", "-axwwo", "rss=,%cpu=,comm="]).splitlines():
        rss, pct, comm = line.split(None, 2)
        app = re.search(r"/([^/]+)\.app/", comm)
        name = app[1] if app else os.path.basename(comm)
        mem[name] += int(rss) * 1024
        cpu[name] += float(pct.replace(",", "."))
    print("\nMEMORY (all processes of an app; shared memory is counted several times)")
    for name, n in sorted(mem.items(), key=lambda x: -x[1])[:8]:
        print(f"  {fmt(n):>9}  {name}")
    print("\nPROCESSOR (100% = one core; 5% and up)")
    for name, n in sorted(cpu.items(), key=lambda x: -x[1])[:8]:
        if n >= 5:
            print(f"  {n:>7.0f}%  {name}")


def cmd_decide(a):
    items = resolve(a.ids)
    with state(write=True) as s:
        for it in items:
            k = key(it.id, s["salt"])
            s["decisions"][k] = {"d": a.choice, "at": dt.date.today().isoformat()}
            if s["in_progress"] == k:
                s["in_progress"] = None  # the user has just decided
    print(f"Saved: {a.choice} for {len(items)} item(s).")


def sign(items, stamp, salt):
    """Token tied to the exact items, paths, inodes and commands: any difference voids it."""
    body = [[it.id, it.method, it.cmd, [[p, os.lstat(p).st_dev, os.lstat(p).st_ino] for p in live(it)]]
            for it in sorted(items, key=lambda i: i.id)]
    return f"{stamp}." + hmac.new(salt.encode(), json.dumps([stamp, body]).encode(), hashlib.sha256).hexdigest()[:24]


def prepared(ids):
    items = resolve(ids)
    with state() as s:
        kept = [i.id for i in items if decision(s, i.id) == "keep"]
        salt = s["salt"]
    if kept:
        die(f"'keep' decision recorded for {', '.join(kept)}. Use 'decide remove' if it has changed.")
    guard(items)
    return items, salt


def cmd_plan(a):
    items, salt = prepared(a.ids)
    ready = [i for i in items if actionable(i)]
    for it in items:
        sizes = measure([it]) if it.paths else {}
        ok = live(it)
        if ok:
            it.size = sum(sizes[p] for p in ok) if all(p in sizes for p in ok) else None
        print(f"{it.title}\n  id: {it.id}")
        if it in ready:
            print(f"  estimated gain: {'≤ ' if it.upto else ''}{fmt(it.size)} · method: {it.method}")
            print(f"  loss: {it.loss}")
            print("  command: " + " ".join(it.cmd) if it.cmd else "  paths:")
            for p in ok[:40]:
                print("    " + short(p))
            if len(ok) > 40:
                print(f"    … and {len(ok) - 40} more in the same folders")
        for p, why in it.blocked:
            print(f"  EXCLUDED {short(p)}: {why}" if p else f"  BLOCKED: {why}")
    if not ready:
        die("nothing in this plan can be executed.")
    trash = sum(i.size or 0 for i in ready if i.method == "Trash")
    direct = sum(i.size or 0 for i in ready if i.method != "Trash")
    print(f"\nTOTAL: {fmt(direct)} freed right away, {fmt(trash)} once the Trash is emptied.")
    print("Nothing has been deleted. After the user's explicit approval (valid for 30 min):")
    ids = " ".join("'" + i.id.replace("'", "'\\''") + "'" for i in ready)
    print(f"  apply --token {sign(ready, int(time.time()), salt)} {ids}")


def erase(p):
    errors = []
    if os.path.isdir(p):
        cb = {"onexc" if sys.version_info >= (3, 12) else "onerror": lambda f, q, e: errors.append(q)}
        shutil.rmtree(p, **cb)
    else:
        os.unlink(p)
    return f"{len(errors)} items not deleted (permissions)" if errors else ""


def trash(p):
    # shortcut: /usr/bin/trash exists since macOS 15; use the Finder through osascript if an older version is needed.
    if not os.path.exists("/usr/bin/trash"):
        return "no command-line Trash (macOS 15 required)"
    r = subprocess.run(["/usr/bin/trash", "-s", p], capture_output=True, text=True, stdin=subprocess.DEVNULL)
    return r.stderr.strip() or "could not move to the Trash" if r.returncode or os.path.lexists(p) else ""


def execute(it):
    """Return (bytes gone from the original location, errors)."""
    paths = live(it)
    before, _ = du([(p, 0) for p in paths])
    errors = []
    if it.cmd:
        try:
            r = subprocess.run(it.cmd, capture_output=True, text=True, errors="replace", timeout=600,
                               stdin=subprocess.DEVNULL, env=ENV)
            if r.returncode:
                errors.append((r.stderr or r.stdout).strip()[-400:] or f"code {r.returncode}")
        except (OSError, subprocess.TimeoutExpired) as e:
            errors.append(str(e))
    else:
        for p in paths:
            why = refusal(p)  # checked again right before acting
            err = why or (erase(p) if it.level == "safe" else trash(p))
            if err:
                errors.append(f"{short(p)} : {err}")
    after, _ = du([(p, 0) for p in paths if os.path.lexists(p)])
    if it.paths:
        gone = sum(before.values()) - sum(after.values())
    else:
        gone = 0 if errors else it.size or 0
    return max(0, gone), errors


def cmd_apply(a):
    items, salt = prepared(a.ids)
    stamp = a.token.split(".")[0]
    if not stamp.isdigit() or not 0 <= time.time() - int(stamp) <= TOKEN_TTL:
        die("token expired or invalid. Make a new plan.")
    if not all(map(actionable, items)) or not hmac.compare_digest(sign(items, int(stamp), salt), a.token):
        die("the situation has changed since the plan. Make a new plan and have it approved.")
    start, direct, trashed, failed = free(), 0, 0, False
    for it in items:
        with state(write=True) as s:
            s["in_progress"] = key(it.id, salt)
        gone, errors = execute(it)
        to_trash = it.method == "Trash"
        with state(write=True) as s:
            s["in_progress"] = None
            if not errors:
                s["decisions"].pop(key(it.id, salt), None)
            s["runs"].append({"at": dt.date.today().isoformat(), "cat": it.cat, "freed": 0 if to_trash else gone,
                              "trashed": gone if to_trash else 0})
        direct, trashed = direct + (0 if to_trash else gone), trashed + (gone if to_trash else 0)
        failed |= bool(errors)
        print(f"{'ERROR' if errors else 'OK'}  {fmt(gone)}  {it.title} ({it.method})")
        for e in errors:
            print("    " + e)
    last = free()
    for _ in range(10):  # APFS gives space back with a delay
        time.sleep(1)
        now = free()
        if abs(now - last) < 1e6:
            break
        last = now
    print(f"\nDeleted: {fmt(direct)} · moved to the Trash: {fmt(trashed)}")
    print(f"Free space: {fmt(start)} → {fmt(free())}, i.e. {fmt(free() - start)} actually gained"
          " (other programs' activity counts too).")
    if trashed:
        print("Space in the Trash is only freed once the user empties it in the Finder.")
    if failed:
        sys.exit(1)


# A file taken from a library or a package should only be removed through its application.
PACKAGE = re.compile(r"\.(app|photoslibrary|photolibrary|musiclibrary|tvlibrary|imovielibrary|fcpbundle|logicx|band|"
                     r"xcarchive|sparsebundle|utm|pvm|vmwarevm)/", re.I)


def cmd_large(a):
    """Large personal files. Names only go to Terminal or the Finder, never to Claude."""
    if a.names and not sys.stdout.isatty():
        die("--names prints personal file names: run it yourself in Terminal.")
    found = sh(["/usr/bin/mdfind", "-onlyin", HOME, "kMDItemFSSize >= 100000000"], 40).splitlines()
    groups, rows = defaultdict(lambda: [0, 0, 9e99]), {}
    for p in found + glob.glob(HOME + "/Downloads/*"):
        if (p.startswith(HOME + "/Library/") or PACKAGE.search(p) or os.path.islink(p) or not os.path.isfile(p)
                or p in rows):
            continue
        ext = os.path.splitext(p)[1].lower() or "(no extension)"
        st = os.stat(p)
        size = st.st_blocks * 512
        if size < 1e8 and ext not in (".dmg", ".pkg", ".iso", ".xip", ".zip", ".ipsw"):
            continue
        top = "~/" + p[len(HOME) + 1:].split("/")[0] if os.path.dirname(p) != HOME else "~"
        rows[p] = (top, size)
        if a.names:
            print(f"{fmt(size):>9}  {dt.date.fromtimestamp(st.st_mtime)}  {short(p)}")
        g = groups[top, ext]
        g[0], g[1], g[2] = g[0] + 1, g[1] + size, min(g[2], st.st_mtime)
    if a.reveal:
        picked = sorted((p for p in rows if rows[p][0] == a.reveal), key=lambda p: -rows[p][1])[:20]
        if not picked:
            die(f"no large file in {a.reveal}. Use a folder listed by 'large'.")
        sh(["/usr/bin/open", "-R", *picked])
        print(f"{len(picked)} files selected in the Finder, {fmt(sum(rows[p][1] for p in picked))}.")
    elif not a.names:
        print("Large personal files (100 MB and up), installers and archives in Downloads.")
        for (top, ext), (n, size, old) in sorted(groups.items(), key=lambda x: -x[1][1])[:25]:
            print(f"  {fmt(size):>9}  {top}  {n} × {ext}, oldest from {dt.date.fromtimestamp(old)}")
        print(f"\nNames are only shown in Terminal: '{os.path.abspath(__file__)}' large --names")
    if not os.access(HOME + "/Downloads", os.R_OK):
        print("Downloads: access denied by macOS.")


def cmd_reset(_):
    for n in ("state.json", "state.json.tmp"):
        if os.path.exists(os.path.join(STATE_DIR, n)):
            os.unlink(os.path.join(STATE_DIR, n))
    print("Decisions and history erased.")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="maccare.py", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, fn, text in (
            ("status", cmd_status, "where the audit stands"),
            ("overview", cmd_overview, "volumes and largest consumers"),
            ("items", cmd_items, "caches, development data, simulators, AI tools, leftovers"),
            ("apps", cmd_apps, "applications: size, last opened, links"),
            ("startup", cmd_startup, "login items and background services"),
            ("perf", cmd_perf, "memory, processor, swap; changes nothing"),
            ("large", cmd_large, "large personal files, without their names"),
            ("decide", cmd_decide, "saves a decision"),
            ("plan", cmd_plan, "simulates and issues a token; deletes nothing"),
            ("apply", cmd_apply, "runs an approved plan"),
            ("reset", cmd_reset, "forgets decisions and history")):
        p = sub.add_parser(name, help=text)
        p.set_defaults(fn=fn)
        if name == "decide":
            p.add_argument("choice", choices=["keep", "remove", "later"])
        if name == "apply":
            p.add_argument("--token", required=True)
        if name in ("decide", "plan", "apply"):
            p.add_argument("ids", nargs="+")
        if name == "startup":
            p.add_argument("--all", action="store_true")
        if name == "items":
            p.add_argument("group", nargs="?", choices=sorted(GROUPS))
        if name == "large":
            p.add_argument("--names", action="store_true")
            p.add_argument("--reveal", metavar="FOLDER")
    a = ap.parse_args(argv)
    a.fn(a)


if __name__ == "__main__":
    if os.getuid() == 0:
        die("never run this tool as root or with sudo.")
    main()
