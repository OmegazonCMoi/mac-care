#!/usr/bin/python3
"""Engine tests on a fake home folder. Nothing real is deleted.

/usr/bin/python3 ~/.claude/skills/mac-care/scripts/test_maccare.py
"""
import contextlib
import importlib.util
import io
import json
import os
import re
import shutil
import stat
import tempfile
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent


def load(name):
    spec = importlib.util.spec_from_file_location(name, HERE / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    import sys
    sys.modules[name] = mod  # required by dataclass
    spec.loader.exec_module(mod)
    return mod


m, guard = load("maccare"), load("guard")
REAL_CATALOG = m.CATALOG


class Base(unittest.TestCase):
    def setUp(self):
        self.home = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.home)
        m.HOME, m.STATE_DIR, m.APP_DIRS = self.home, self.home + "/.local/state/mac-care", ["~/Applications"]
        # Test catalog without native commands: npm, brew or simctl would act on the real account.
        m.CATALOG = [
            {"id": "npm-cache", "cat": "dev", "level": "safe", "title": "npm", "paths": ["~/.npm/_cacache"],
             "what": "w", "loss": "l"},
            {"id": "npx", "cat": "dev", "level": "safe", "title": "npx", "paths": ["~/.npm/_npx/*"],
             "what": "w", "loss": "l"},
            {"id": "backups", "cat": "info", "level": "info", "title": "b", "what": "w", "loss": "l",
             "paths": ["~/Library/Application Support/MobileSync/Backup"]}]
        self.bin = []
        m.trash = lambda p: (self.bin.append(p), shutil.rmtree(p))[0] or ""

    def make(self, rel, size=2_000_000):
        p = os.path.join(self.home, rel)
        os.makedirs(p)
        with open(p + "/data.bin", "wb") as f:
            f.write(os.urandom(size))
        return p

    def app(self, name, bid):
        p = self.make(f"Applications/{name}.app/Contents")
        with open(p + "/Info.plist", "wb") as f:
            m.plistlib.dump({"CFBundleIdentifier": bid}, f)

    def run_cli(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            m.main(list(args))
        return out.getvalue()

    def plan(self, *ids):
        return re.search(r"--token (\S+)", self.run_cli("plan", *ids))[1]


class Refusals(Base):
    def test_never_deletable(self):
        for rel in ("Documents/x", "Desktop/x", "Pictures/x", "Developer/project", ".ssh/x", ".config/x",
                    "Library/Keychains/x", "Library/Mobile Documents/x", "Library/Mail/x", "Library/Messages/x",
                    "Library/Application Support/MobileSync/Backup", "Library/Application Support/AddressBook",
                    "Library/Application Support/com.vercel.token", "Library/Application Support/1Password",
                    "Library/Application Support/Postgres", "Library/Containers/com.apple.Notes",
                    "Library/Group Containers/group.com.apple.notes", "Library/Caches/CloudKit"):
            self.assertIsNotNone(m.refusal(self.make(rel)), rel)
        for p in ("/", "/System", "/Library", "/Applications", self.home, self.home + "/Library",
                  self.home + "/Library/Caches", self.home + "/.npm", self.home + "/.npm/../Documents/x",
                  self.home + "/.npm/", "relative", ""):
            self.assertIsNotNone(m.refusal(p), p)

    def test_symlinks(self):
        docs = self.make("Documents/important")
        os.makedirs(self.home + "/.npm")
        os.symlink(docs, self.home + "/.npm/_cacache")
        self.assertIsNotNone(m.refusal(self.home + "/.npm/_cacache"))
        os.symlink(self.home + "/Documents", self.home + "/.cache")
        self.assertIsNotNone(m.refusal(self.home + "/.cache/important"))

    def test_mount_inside_and_normal_case(self):
        p = self.make(".npm/_cacache")
        self.assertIsNone(m.refusal(p))
        self.assertIsNotNone(m.refusal(p, [p + "/vol"]))

    def test_git_and_open_file_block(self):
        repo = self.make("Library/Caches/tool")
        os.makedirs(repo + "/a/.git")
        busy = self.make("Library/Caches/busy")
        items = [i for i in m.discover() if i.id in ("cache:tool", "cache:busy")]
        with open(busy + "/data.bin"):
            m.guard(items)
        self.assertEqual({i.id: m.actionable(i) for i in items}, {"cache:tool": False, "cache:busy": False})


class Flow(Base):
    def test_plan_is_dry_then_apply(self):
        p, keep = self.make(".npm/_cacache"), self.make("Documents/thesis")
        token = self.plan("npm-cache")
        self.assertTrue(os.path.exists(p))
        out = self.run_cli("apply", "--token", token, "npm-cache")
        self.assertFalse(os.path.exists(p))
        self.assertTrue(os.path.exists(keep + "/data.bin"))
        self.assertIn("Deleted: 2.0 MB", out)
        self.assertIn("1 operations", self.run_cli("status"))

    def test_symlink_inside_is_not_followed(self):
        docs, p = self.make("Documents/thesis"), self.make(".npm/_cacache")
        os.symlink(docs, p + "/link")
        self.run_cli("apply", "--token", self.plan("npm-cache"), "npm-cache")
        self.assertTrue(os.path.exists(docs + "/data.bin"))

    def test_token_refused_when_anything_changes(self):
        p, other = self.make(".npm/_cacache"), self.make(".npm/_npx/a")
        token = self.plan("npm-cache")
        with self.assertRaises(SystemExit):
            self.run_cli("apply", "--token", token, "npm-cache", "npx")
        old = f"{int(time.time()) - m.TOKEN_TTL - 5}.{token.split('.')[1]}"
        for bad in (old, "x", "9.9", token[:-1]):
            with self.assertRaises(SystemExit):
                self.run_cli("apply", "--token", bad, "npm-cache")
        os.rename(p, p + "-old")
        self.make(".npm/_cacache")
        with self.assertRaises(SystemExit):
            self.run_cli("apply", "--token", token, "npm-cache")
        self.assertTrue(os.path.exists(p) and os.path.exists(other))

    def test_keep_blocks_and_info_never_runs(self):
        self.make(".npm/_cacache")
        self.make("Library/Application Support/MobileSync/Backup")
        self.run_cli("decide", "keep", "npm-cache")
        for i in ("npm-cache", "backups", "unknown"):
            with self.assertRaises(SystemExit):
                self.plan(i)

    def test_app_goes_to_trash_and_data_needs_app(self):
        self.app("Oldie", "org.old.app")
        self.make("Library/Containers/org.old.app")
        with self.assertRaises(SystemExit):
            self.plan("appdata:org.old.app")
        ids = ("app:org.old.app", "appdata:org.old.app")
        self.run_cli("apply", "--token", self.plan(*ids), *ids)
        self.assertEqual(len(self.bin), 2)

    def test_resume_without_inventory(self):
        self.app("Topsecret", "org.confidential.app")
        self.make("Library/Application Support/personal-leftover")
        self.run_cli("decide", "keep", "app:org.confidential.app")
        left = "leftover:Application Support/personal-leftover"
        self.run_cli("decide", "later", left)
        with m.state(write=True) as s:
            s["in_progress"] = m.key(left, s["salt"])
        f = Path(m.STATE_DIR, "state.json")
        raw = f.read_text()
        for word in ("confidential", "opsecret", "personal", self.home):
            self.assertNotIn(word, raw)
        self.assertEqual(stat.S_IMODE(f.stat().st_mode), 0o600)
        self.assertIn("INTERRUPTED", self.run_cli("status"))
        items = self.run_cli("items")
        self.assertIn("[to review] [INTERRUPTED]", items)
        self.assertNotIn("opsecret", self.run_cli("apps"))

    def test_failed_deletion_is_reported(self):
        p = self.make(".npm/_cacache")
        os.makedirs(p + "/ro")
        Path(p + "/ro/f").write_text("x")
        os.chmod(p + "/ro", 0o500)
        try:
            with self.assertRaises(SystemExit):
                self.run_cli("apply", "--token", self.plan("npm-cache"), "npm-cache")
            self.assertTrue(os.path.exists(p + "/ro/f"))
        finally:
            os.chmod(p + "/ro", 0o700)


class Modules(Base):
    def age(self, p, days):
        t = time.time() - days * 86400
        for d, _, fs in os.walk(p):
            for x in [d] + [os.path.join(d, n) for n in fs]:
                os.utime(x, (t, t))

    def test_open_claude_sessions_are_excluded(self):
        m.CATALOG = [{"id": "claude-tmp", "cat": "ai", "level": "ask", "split": True, "title": "s", "what": "w",
                      "loss": "l", "paths": ["~/.cache/s/*"]}]
        old, new = self.make(".cache/s/1"), self.make(".cache/s/2")
        self.age(old, 5)
        sessions = self.make(".claude/sessions")
        live = Path(sessions, "a.json")
        live.write_text(json.dumps({"pid": os.getpid(), "startedAt": (time.time() - 86400) * 1000}))

        def usable():
            items = m.catalog_items()
            m.guard(items)
            return {i.paths[0]: m.actionable(i) for i in items}
        self.assertEqual(usable(), {old: True, new: False})
        live.write_text("{unreadable")
        self.assertEqual(usable(), {old: False, new: False})

    def test_real_claude_tmp_scope(self):
        base = f"/private/tmp/claude-{os.getuid()}"
        self.assertTrue(m.allowed(base + "/s/1"))
        for p in (base, base + "/s", "/private/tmp/x", "/private/tmp/claude-0/s/1"):
            self.assertFalse(m.allowed(p), p)

    def test_only_replaced_versions_are_offered(self):
        paths = [self.make(f".local/share/claude/versions/{n}") for n in (1, 2, 3)]
        for p, days in zip(paths, (30, 20, 10)):
            self.age(p, days)
        os.makedirs(self.home + "/.local/bin")
        os.symlink(paths[0] + "/data.bin", self.home + "/.local/bin/claude")
        self.assertEqual(m.old_versions(paths), [paths[1]])
        os.symlink(paths[1], self.home + "/.local/share/claude/current")
        self.assertEqual(m.old_versions(paths), [])

    def test_agents(self):
        d = self.home + "/Library/LaunchAgents"
        os.makedirs(d)
        for name, prog in (("org.gone", "/no/where"), ("org.here", "/bin/ls"), ("com.apple.x", "/bin/ls")):
            with open(f"{d}/{name}.plist", "wb") as f:
                m.plistlib.dump({"Label": name, "ProgramArguments": [prog]}, f)
        items = {i.id: i for i in m.agent_items() if i.level == "ask"}
        m.guard(list(items.values()))
        self.assertIn("PROGRAM MISSING", items["agent:org.gone"].note)
        self.assertNotIn("MISSING", items["agent:org.here"].note)
        self.assertFalse(m.actionable(items["agent:com.apple.x"]))
        self.assertEqual(items["agent:org.gone"].method, "Trash")

    def test_registry_is_parsed_and_only_read_on_demand(self):
        real, calls = m.sh, []
        self.addCleanup(setattr, m, "sh", real)
        entry = (" #{n}:\n        Name: {name}\n        Developer Name: Ed\n        Type: {kind} (0x2)\n"
                 "        Disposition: [{flags}] (0x2)\n        Identifier: {n}.org.{name}\n"
                 "  Embedded Item Identifiers:\n    #1: 16.x\n\n")
        dump = (" Records for UID 501 : A\n\n Items:\n\n".replace("501", str(os.getuid()))
                + entry.format(n=2, name="One", kind="app", flags="enabled, allowed, notified")
                + entry.format(n=3, name="Two", kind="app", flags="disabled, allowed, notified")
                + entry.format(n=8, name="Three", kind="legacy agent", flags="enabled, disallowed, notified")
                + entry.format(n=9, name="Ed", kind="developer", flags="enabled, allowed")
                + " Records for UID 99999 : B\n\n" + entry.format(n=4, name="Other", kind="app", flags="enabled, allowed"))
        m.sh = lambda cmd, timeout=30: (calls.append(cmd), dump if "sfltool" in cmd[0] else real(cmd, timeout))[1]
        self.assertEqual({r[:2] for r in m.login_items()}, {("active", "One"), ("inactive", "Two"), ("off", "org.Three")})
        calls.clear()
        self.run_cli("startup")
        self.assertFalse([c for c in calls if "sfltool" in c[0]])

    def test_large_reveals_without_naming(self):
        big, lib = self.home + "/Desktop/private-movie.mov", self.home + "/Pictures/P.photoslibrary/originals/a.mov"
        for p in (big, lib):
            os.makedirs(os.path.dirname(p))
            with open(p, "wb") as f:
                f.write(b"x" * 101_000_000)
        real, opened = m.sh, []
        self.addCleanup(setattr, m, "sh", real)
        m.sh = lambda cmd, timeout=30: f"{big}\n{lib}" if "mdfind" in cmd[0] else opened.append(cmd) or ""
        out = self.run_cli("large") + self.run_cli("large", "--reveal", "~/Desktop")
        self.assertIn("~/Desktop", out)
        self.assertNotIn("private-movie", out)
        self.assertNotIn("Pictures", out)
        self.assertEqual(opened, [["/usr/bin/open", "-R", big]])

    def test_group_filter_and_perf(self):
        self.make(".npm/_cacache", 21_000_000)
        self.assertIn("npm-cache", self.run_cli("items", "dev"))
        self.assertNotIn("npm-cache", self.run_cli("items", "ai"))
        self.assertIn("MEMORY", self.run_cli("perf"))


class Static(Base):
    def test_catalog(self):
        ids = [c["id"] for c in REAL_CATALOG]
        self.assertEqual(len(ids), len(set(ids)))
        for c in REAL_CATALOG:
            self.assertTrue({"id", "cat", "level", "title", "paths", "what", "loss"} <= set(c), c["id"])
            self.assertIn(c["level"], ("safe", "ask", "info"))
            self.assertNotIn("sudo", c.get("cmd", []))
            self.assertIn(c["cat"], set().union(*m.GROUPS.values()), c["id"])
            if c["level"] != "info":
                for p in c["paths"]:
                    self.assertTrue(m.allowed(m.full(p.replace("*", "x"))), p)

    def test_owner_guess_is_conservative(self):
        apps = [{"bid": "com.jetbrains.rider", "name": "Rider"}, {"bid": "company.thebrowser.dia", "name": "Dia"}]
        for n in ("JetBrains", "com.jetbrains.toolbox", "Dia", "DiaPatches", "ABCDE12345.com.jetbrains.x"):
            self.assertTrue(m.owned(n, apps), n)
        for n in ("old-launcher", "com.acme.widget"):
            self.assertFalse(m.owned(n, apps), n)

    def test_no_network_no_shell_no_sudo(self):
        for f in ("maccare.py", "guard.py"):
            src = (HERE / f).read_text()
            self.assertNotRegex(src, r"import (socket|urllib|http|ssl|ftplib|smtplib|requests)|shell=True|os\.system")
        self.assertNotRegex((HERE / "maccare.py").read_text(), r'\[\s*"(/usr/bin/)?(sudo|curl|rm|ssh|scp)"')

    def test_names_never_leave_terminal(self):
        with self.assertRaises(SystemExit):
            self.run_cli("large", "--names")

    def test_guard_hook(self):
        for c in ('"/x/maccare.py" apply --token 1.a npm-cache', "a && /x/maccare.py apply --token t b",
                  "/x/maccare.py reset", "rm -rf ~/x", "cd /tmp; sudo ls", "find . -name x -delete", "ls | xargs -0 rm",
                  "/bin/rm x", "brew cleanup", "docker system prune -af", "xcrun simctl delete all", "npm cache clean --force",
                  "mv a ~/.Trash/", "python3 -c 'import shutil; shutil.rmtree(1)'", "tmutil deletelocalsnapshots /",
                  "diskutil apfs deleteVolume disk3s1", "ollama rm x"):
            self.assertIsNotNone(guard.reason(c), c)
        for c in ("/x/maccare.py plan npm-cache", "/x/maccare.py items", "ls -la", "git status", "npm run build",
                  "grep -rn format src", "open -R /Applications/Arc.app"):
            self.assertIsNone(guard.reason(c), c)


if __name__ == "__main__":
    unittest.main()
