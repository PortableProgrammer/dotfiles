#!/usr/bin/env python3
"""Tests bin/obsidian-defaults.sh against throwaway vaults and a fake $HOME.

    python3 tests/obsidian_defaults_test.py
"""
import json, os, shutil, subprocess, tempfile, time, unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
THEME = "Some Theme"


class ObsidianDefaults(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.home)
        self.repo = self.home + "/repo"
        for d in ("bin", "mac/.zshrc.d", f"resources/obsidian/themes/{THEME}"):
            os.makedirs(f"{self.repo}/{d}")
        shutil.copy(REPO + "/bin/obsidian-defaults.sh", self.repo + "/bin/")
        shutil.copy(REPO + "/mac/.zshrc.d/895_obsidian.sh", self.repo + "/mac/.zshrc.d/")
        self.write(f"{self.repo}/resources/obsidian/themes/{THEME}/theme.css", "css")
        self.defaults(app={"readableLineLength": False}, appearance={"cssTheme": THEME})
        self.vaults = []

    def write(self, path, text):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(text)

    def read(self, path):
        with open(path) as f:
            return f.read()

    def defaults(self, **files):
        for name, value in files.items():
            self.write(f"{self.repo}/resources/obsidian/{name}.json", json.dumps(value))

    def vault(self, name, **files):
        path = f"{self.home}/{name}"
        os.makedirs(path)
        for f, value in files.items():
            self.write(f"{path}/.obsidian/{f}.json", value if isinstance(value, str) else json.dumps(value))
        self.register(path)
        return path

    def register(self, path):
        self.vaults.append(path)
        self.write(self.home + "/Library/Application Support/obsidian/obsidian.json",
                   json.dumps({"vaults": {str(i): {"path": p} for i, p in enumerate(self.vaults)}}))

    def env(self):
        env = {k: v for k, v in os.environ.items() if not k.startswith("XDG_")}
        return {**env, "HOME": self.home}

    def run_script(self, *args):
        return subprocess.run([self.repo + "/bin/obsidian-defaults.sh", *args],
                              env=self.env(), capture_output=True, text=True)

    def get(self, vault, name="app"):
        return json.loads(self.read(f"{vault}/.obsidian/{name}.json"))

    def test_new_vault(self):
        v = self.vault("it's a vault")   # no .obsidian at all
        self.assertEqual(self.run_script().returncode, 0)
        self.assertEqual(self.get(v), {"readableLineLength": False})
        self.assertEqual(self.get(v, "appearance"), {"cssTheme": THEME})
        self.assertTrue(os.path.exists(f"{v}/.obsidian/themes/{THEME}/theme.css"))

    def test_keeps_choices_and_other_settings(self):
        v = self.vault("v", app={"readableLineLength": True, "useMarkdownLinks": True},
                       appearance={"cssTheme": ""})   # "" is Obsidian's default theme, chosen
        self.run_script()
        self.assertEqual(self.get(v), {"readableLineLength": True, "useMarkdownLinks": True})
        self.assertEqual(self.get(v, "appearance"), {"cssTheme": ""})
        self.assertFalse(os.path.exists(f"{v}/.obsidian/themes"))

    def test_up_to_date_file_is_not_rewritten(self):
        text = '{\n    "readableLineLength":   false\n}\n\n'
        v = self.vault("v", app=text)
        self.run_script()
        self.assertEqual(self.read(v + "/.obsidian/app.json"), text)

    def test_matches_obsidian_formatting(self):
        v = self.vault("v", app='{\n  "é": 1\n}')
        self.run_script()
        self.assertEqual(self.read(v + "/.obsidian/app.json"),
                         '{\n  "é": 1,\n  "readableLineLength": false\n}')

    def test_changed_default_follows_unless_overridden(self):
        follows, had_it, own = (self.vault("a"), self.vault("b", app={"size": 1}),
                                self.vault("c", app={"size": 5}))
        self.defaults(app={"size": 1})
        self.run_script()
        self.defaults(app={"size": 2})
        self.run_script()
        self.assertEqual([self.get(v)["size"] for v in (follows, had_it, own)], [2, 2, 5])
        # A later choice sticks, even after the default changes again.
        self.write(follows + "/.obsidian/app.json", '{"size": 1}')
        self.run_script()
        self.defaults(app={"size": 3})
        self.run_script()
        self.assertEqual([self.get(v)["size"] for v in (follows, had_it, own)], [1, 3, 5])

    def test_invalid_settings_are_left_alone_and_others_still_run(self):
        bad, empty, good = self.vault("bad", app="{oops"), self.vault("empty", app=""), self.vault("good")
        r = self.run_script()
        self.assertEqual(r.returncode, 1)
        self.assertIn("/bad:", r.stderr)
        self.assertEqual(self.read(bad + "/.obsidian/app.json"), "{oops")
        self.assertEqual(self.read(empty + "/.obsidian/app.json"), "")
        self.assertEqual(os.listdir(bad + "/.obsidian"), ["app.json"])
        self.assertEqual(self.get(good), {"readableLineLength": False})

    def test_missing_vault_and_no_obsidian(self):
        self.assertEqual(self.run_script().returncode, 0)   # no registry
        self.register(self.home + "/gone")
        self.assertEqual(self.run_script().returncode, 0)
        self.assertFalse(os.path.exists(self.home + "/gone"))

    def test_dry_run_writes_nothing(self):
        v = self.vault("v")
        self.assertIn("readableLineLength=false", self.run_script("--dry-run").stdout)
        self.assertEqual(os.listdir(v), [])
        self.assertFalse(os.path.exists(self.home + "/.local"))

    def shell(self):
        link = self.home + "/895.sh"   # sourced through a symlink, as stow sets it up
        if not os.path.exists(link):
            os.symlink(self.repo + "/mac/.zshrc.d/895_obsidian.sh", link)
        r = subprocess.run(["/bin/zsh", "-fc", f"source {link}"], env=self.env(),
                           capture_output=True, text=True)
        time.sleep(1.5)   # it works in the background
        return r.stdout + r.stderr

    def test_shell_hook(self):
        first = self.vault("a")
        self.assertEqual(self.shell(), "")
        self.assertEqual(self.get(first), {"readableLineLength": False})
        state = self.home + "/.local/state/obsidian-defaults.json"
        ran = os.stat(state).st_mtime_ns
        self.shell()
        self.assertEqual(os.stat(state).st_mtime_ns, ran)   # nothing changed, didn't run
        self.vault("bad", app="{oops")
        self.assertEqual(self.shell(), "")
        self.assertIn("/bad:", self.shell())   # reported by the next shell


if __name__ == "__main__":
    unittest.main()
