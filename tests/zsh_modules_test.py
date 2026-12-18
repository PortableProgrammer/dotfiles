#!/usr/bin/env python3
"""Tests the p10k updater and the completion modules.

    python3 tests/zsh_modules_test.py
"""
import os, shutil, subprocess, tempfile, unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ALIASES = f"source {REPO}/common/.zshrc.d/110_aliases.sh"
MAC_ALIASES = f"source {REPO}/mac/.zshrc.d/899_mac_aliases.sh"


class ZshModules(unittest.TestCase):
    def setUp(self):
        self.home = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.home)
        self.theme = self.home + "/.oh-my-zsh/custom/themes/powerlevel10k"

    def sh(self, *cmd):
        return subprocess.run(cmd, check=True, capture_output=True, text=True).stdout.strip()

    def zsh(self, script):
        env = {k: v for k, v in os.environ.items() if not k.startswith("ZSH")}
        return subprocess.run(["/bin/zsh", "-fc", script], env={**env, "HOME": self.home},
                              capture_output=True, text=True)

    def commit(self, repo, text):
        self.sh("git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t@example.com",
                "-c", "commit.gpgsign=false", "commit", "-q", "--allow-empty", "-m", text)

    def test_updates_a_shallow_clone(self):
        up = self.home + "/upstream"
        self.sh("git", "init", "-q", up)
        self.commit(up, "one")
        self.sh("git", "clone", "-q", "--depth=1", "file://" + up, self.theme)   # as install.sh does
        self.commit(up, "two")
        self.assertEqual(self.zsh(ALIASES + "; _update_p10k").returncode, 0)
        self.assertEqual(self.sh("git", "-C", self.theme, "log", "-1", "--format=%s"), "two")

    def test_failure_or_no_theme_does_not_stop_the_chain(self):
        r = self.zsh(ALIASES + "; _update_p10k && echo next")
        self.assertEqual(r.stdout, "next\n")
        self.sh("git", "init", "-q", self.theme)   # no remote, so the pull fails
        self.assertIn("next", self.zsh(ALIASES + "; _update_p10k && echo next").stdout)

    def test_both_update_aliases_run_it_before_omz(self):
        # `omz update` can replace the shell, so nothing after it would run.
        for modules in (ALIASES, f"{ALIASES}; {MAC_ALIASES}"):
            update = self.zsh(modules + "; print -r -- $aliases[update]").stdout
            self.assertIn("_update_p10k", update.split("omz update")[0])

    def test_docker_completions_load_with_one_compinit(self):
        os.makedirs(self.home + "/.docker/completions")
        with open(self.home + "/.docker/completions/_docker", "w") as f:
            f.write("#compdef docker\n")
        r = self.zsh(f"source {REPO}/mac/.zshrc.d/020_completions.sh; autoload -Uz compinit; compinit -u;"
                     "compinit() { echo AGAIN }; "
                     f"source {REPO}/mac/.zshrc.d/898_mac_env.sh; print $_comps[docker] $_comps[tsh]")
        self.assertEqual(r.stdout, "_docker _tsh\n", r.stderr)


if __name__ == "__main__":
    unittest.main()
