#!/usr/bin/env python3
"""Tests bin/rdp.sh against a fake Windows App, `open` and homelab checkout.

    python3 tests/rdp_test.py
"""
import json, os, shutil, subprocess, tempfile, unittest
from urllib.parse import unquote

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

INVENTORY = """
windows_active_directory: {hosts: {dc-01.example.test: {}}}
hyper_v: {hosts: {bighost-1.example.test: {}}}
physical: {children: {hyper_v: }}
windows: {children: {windows_active_directory: , physical: }, vars: {x: 1}}
linux: {hosts: {penguin.example.test: {}}}
"""
KEYS = "windows_ssh_keys_user_keys: {someone_admin: [k], automation: [k]}\n"

# Stores connections as JSON. Like the real one, it exits 0 whatever happens.
FAKE_APP = r'''#!/usr/bin/env python3
import json, os, sys
db = os.environ["FAKE_DB"]; s = json.load(open(db)); a = sys.argv[3:]
names = {"--hostname": "full address:s", "--username": "username:s", "--fullscreen": "screen mode id:i",
         "--retina": "forcehidpioptimizations:i", "--scaling": "smart sizing:i", "--dynamicdisplay": "dynamic resolution:i",
         "--redirectprinters": "redirectprinters:i", "--redirectsmartcards": "redirectsmartcards:i"}
if a[0] == "list":
    for i, c in s.items(): print('"%s", %s' % (c["name"], i))
elif a[0] == "export":
    for k, v in s.get(a[1], {}).items(): print(k + ":" + v)
elif a[0] == "write" and not os.environ.get("FAKE_BROKEN"):
    c = s.setdefault(a[1], {"name": ""})
    for k, v in zip(a[2::2], a[3::2]):
        if k in ("--friendlyname", "--group"): c[{"--friendlyname": "name", "--group": "group"}[k]] = v
        elif k == "--fullscreen": c[names[k]] = "2" if v == "true" else "1"
        else: c[names[k]] = {"true": "1", "false": "0"}.get(v, v)
    json.dump(s, open(db, "w"))
'''


class Rdp(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.home)
        self.write("homelab/ansible/inventory.yml", INVENTORY)
        self.write("homelab/ansible/playbooks/roles/windows_ssh_keys/defaults/main.yml", KEYS)
        self.write("app", FAKE_APP, 0o755)
        self.write("bin/open", '#!/bin/sh\nprintf %s "$1" > "$FAKE_OPENED"\n', 0o755)
        self.save({})

    def write(self, path, text, mode=0o644):
        path = f"{self.home}/{path}"
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(text)
        os.chmod(path, mode)

    def save(self, db):
        self.write("db.json", json.dumps(db))

    def saved(self):
        with open(self.home + "/db.json") as f:
            return json.load(f)

    def rdp(self, *args, **env):
        return subprocess.run([REPO + "/bin/rdp.sh", *args], capture_output=True, text=True, env={
            **os.environ, "PATH": f"{self.home}/bin:{os.environ['PATH']}", "HOME": self.home,
            "HOMELAB_DIR": self.home + "/homelab", "WINDOWS_APP": self.home + "/app",
            "FAKE_DB": self.home + "/db.json", "FAKE_OPENED": self.home + "/opened", **env})

    def opened(self, *args, **env):
        r = self.rdp(*args, **env)
        with open(self.home + "/opened") as f:
            uri = f.read()
        self.assertTrue(uri.startswith("rdp://"))
        return dict(map(unquote, p.split("=", 1)) for p in uri[6:].split("&")), r

    def test_sync_creates_only_windows_hosts(self):
        r = self.rdp("--sync")
        self.assertEqual(r.returncode, 0, r.stderr)
        by_name = {c["name"]: c for c in self.saved().values()}
        self.assertEqual(set(by_name), {"DC-01", "Bighost-1"})
        dc = by_name["DC-01"]
        self.assertEqual(dc["username:s"], "someone_admin@example.test")
        self.assertEqual((dc["group"], by_name["Bighost-1"]["group"]), ("Active Directory", "Hyper-V Hosts"))
        self.assertEqual([dc["screen mode id:i"], dc["forcehidpioptimizations:i"], dc["redirectprinters:i"]],
                         ["1", "1", "0"])

    def test_sync_updates_existing_without_duplicating_or_renaming(self):
        self.save({"OLD": {"name": "My DC", "full address:s": "DC-01.example.test", "redirectclipboard:i": "0"},
                   "OTHER": {"name": "Elsewhere", "full address:s": "x.example.org"}})
        self.rdp("--sync")
        self.rdp("--sync")
        db = self.saved()
        self.assertEqual(len(db), 3)   # OLD, OTHER and bighost-1
        self.assertEqual((db["OLD"]["name"], db["OLD"]["redirectclipboard:i"]), ("My DC", "0"))
        self.assertNotIn("group", db["OLD"])
        self.assertEqual(db["OLD"]["redirectprinters:i"], "0")
        self.assertEqual(db["OTHER"], {"name": "Elsewhere", "full address:s": "x.example.org"})

    def test_sync_notices_when_the_app_did_nothing(self):
        r = self.rdp("--sync", FAKE_BROKEN="1")
        self.assertEqual(r.returncode, 1)
        self.assertIn("not applied", r.stderr)

    def test_open(self):
        for given, address in (("DC-01", "dc-01.example.test"), ("10.0.0.5", "10.0.0.5"),
                               ("other.example.org", "other.example.org")):
            p, r = self.opened(given)
            self.assertEqual(p["full address"], "s:" + address)
            self.assertEqual(p["username"], "s:someone_admin@example.test")
            self.assertEqual((p["screen mode id"], p["forcehidpioptimizations"]), ("i:1", "i:1"))
            self.assertEqual(r.stderr, "")

    def test_open_without_homelab(self):
        p, _ = self.opened("10.0.0.5", HOMELAB_DIR="/nonexistent")
        self.assertEqual(p["full address"], "s:10.0.0.5")
        self.assertNotIn("username", p)
        self.assertEqual(self.rdp("--sync", HOMELAB_DIR="/nonexistent").returncode, 1)

    def test_bad_arguments_open_nothing(self):
        for args in ((), ("--snyc",)):
            self.assertEqual(self.rdp(*args).returncode, 2)
        self.assertFalse(os.path.exists(self.home + "/opened"))


if __name__ == "__main__":
    unittest.main()
