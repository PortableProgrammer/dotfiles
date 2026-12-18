#!/usr/bin/env python3
"""Tests mac/.zshrc.d/896_terminal_marks.sh against the real zsh and p10k.

Runs an interactive zsh on a pty and feeds its output to a small model of
Terminal.app's screen that tracks marks the way Terminal 2.15 does (read from its
disassembly): Return marks the cursor's logical line, ESC[J keeps the mark on the
cursor's row and clears those below, ESC[M moves rows with their marks.

It is a model: it can't prove Terminal itself behaves. Needs p10k in ~/.oh-my-zsh.

    python3 tests/terminal_marks_test.py
"""
import fcntl, os, pty, re, select, shutil, struct, sys, tempfile, termios, time, unicodedata
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
P10K = os.path.expanduser("~/.oh-my-zsh/custom/themes/powerlevel10k/powerlevel10k.zsh-theme")
COLS, ROWS = 80, 24


class Row:
    def __init__(self):
        self.clear()

    def clear(self):
        self.ch, self.mark, self.wrapped = {}, False, False

    def text(self):
        return "".join(self.ch.get(i, " ") for i in range(max(self.ch, default=-1) + 1)).rstrip()


class Screen:
    SEQ = re.compile(r"\x1b\[([?>]?)([\d;]*)([@-~])|\x1b\].*?(?:\x07|\x1b\\)|\x1b[78=>]", re.S)

    def __init__(self):
        self.scroll, self.rows = [], [Row() for _ in range(ROWS)]
        self.r = self.c = 0
        self.saved, self.buf = (0, 0), ""

    def lines(self):
        return self.scroll + self.rows

    def press_return(self):
        r = self.r
        while r and self.rows[r - 1].wrapped:
            r -= 1
        if self.c >= 2:
            self.rows[r].mark = True

    def down(self):
        if self.r == ROWS - 1:
            self.scroll.append(self.rows.pop(0))
            self.rows.append(Row())
        else:
            self.r += 1

    def feed(self, data):
        self.buf += data
        while self.buf:
            if self.buf[0] == "\x1b":
                m = self.SEQ.match(self.buf)
                if not m:
                    if len(self.buf) > 4000:
                        raise AssertionError(f"unparsed {self.buf[:40]!r}")
                    return
                self.buf = self.buf[m.end():]
                self.escape(m)
            else:
                ch, self.buf = self.buf[0], self.buf[1:]
                self.char(ch)

    def char(self, ch):
        if ch == "\r":
            self.c = 0
        elif ch == "\n":
            self.down()
        elif ch == "\b":
            self.c = max(0, min(self.c, COLS - 1) - 1)
        elif ch >= " ":
            w = 2 if unicodedata.east_asian_width(ch) in "WF" else 1
            if self.c + w > COLS:
                self.rows[self.r].wrapped = True
                self.down()
                self.c = 0
            self.rows[self.r].ch[self.c] = ch
            self.c += w

    def escape(self, m):
        s = m.group(0)
        if s == "\x1b7":
            self.saved = (self.r, self.c)
        elif s == "\x1b8":
            self.r, self.c = self.saved
        if m.group(3) is None or m.group(1):
            return
        op, row = m.group(3), self.rows[self.r]
        arg = int(m.group(2)) if m.group(2).isdigit() else 0
        n = arg or 1
        if op == "A": self.r = max(0, self.r - n)
        elif op == "B": self.r = min(ROWS - 1, self.r + n)
        elif op == "C": self.c = min(COLS - 1, self.c + n)
        elif op == "D": self.c = max(0, min(self.c, COLS - 1) - n)
        elif op == "H": self.r = self.c = 0
        elif op == "K":
            row.ch = {} if arg == 2 else {k: v for k, v in row.ch.items() if k < self.c}
            row.wrapped = False
        elif op == "J":
            if arg == 2:
                for x in self.rows: x.clear()
            elif arg == 0:
                row.ch = {k: v for k, v in row.ch.items() if k < self.c}
                row.wrapped = False
                for x in self.rows[self.r + 1:]: x.clear()
        elif op == "P":
            row.ch = {(k if k < self.c else k - n): v for k, v in row.ch.items()
                      if not self.c <= k < self.c + n}
        elif op == "@":
            row.ch = {(k if k < self.c else k + n): v for k, v in row.ch.items()}
        elif op == "M":
            for _ in range(n):
                x = self.rows.pop(self.r)
                if self.r == 0: self.scroll.append(x)
                self.rows.append(Row())
        elif op != "m" and op != "n":
            raise AssertionError(f"unmodelled {s!r}")


class Shell:
    def __init__(self, module=True):
        self.dir = tempfile.mkdtemp()
        self.clip, self.hist = self.dir + "/clip", self.dir + "/hist"
        with open(self.dir + "/.zshrc", "w") as f:
            f.write(f"""
setopt hist_ignore_space
path=({self.dir} $path)
source {P10K}
source {REPO}/common/.p10k.zsh
POWERLEVEL9K_DISABLE_GITSTATUS=true POWERLEVEL9K_INSTANT_PROMPT=off
print banner   # like fastfetch: keeps the first prompt off the top row
{f'source {REPO}/mac/.zshrc.d/896_terminal_marks.sh' if module else ''}
(( $+functions[_term_marks_history] )) && _term_marks_history() {{ cat {self.hist} }}
""")
        with open(self.dir + "/pbcopy", "w") as f:
            f.write(f"#!/bin/sh\ncat > {self.clip}\n")
        os.chmod(self.dir + "/pbcopy", 0o755)
        self.s = Screen()
        pid, self.fd = pty.fork()
        if pid == 0:
            env = {k: os.environ[k] for k in ("HOME", "PATH", "USER") if k in os.environ}
            env.update(ZDOTDIR=self.dir, TERM="xterm-256color", LANG="en_US.UTF-8",
                       TERM_PROGRAM="Apple_Terminal", SHELL_SESSIONS_DISABLE="1",
                       XDG_CACHE_HOME=self.dir)
            os.chdir("/")   # same prompt text in every run
            os.execve("/bin/zsh", ["zsh", "-i"], env)
        fcntl.ioctl(self.fd, termios.TIOCSWINSZ, struct.pack("HHHH", ROWS, COLS, 0, 0))
        self.raw = b""
        self.settle(first=True)

    def settle(self, first=False):
        """Read until quiet; at startup, until the prompt shows up."""
        end, quiet = time.time() + 15, 0
        while time.time() < end and quiet < 5:
            if select.select([self.fd], [], [], 0.1)[0]:
                try:
                    self.raw += os.read(self.fd, 65536)
                except OSError:
                    return
                quiet = 0
                try:
                    text, self.raw = self.raw.decode(), b""
                except UnicodeDecodeError:
                    continue
                self.s.feed(text)
            elif not first or any("❯" in x.text() for x in self.s.rows):
                quiet += 1

    def type(self, text):
        os.write(self.fd, text.encode())
        self.settle()

    def run(self, text):
        self.type(text)
        self.s.press_return()
        self.type("\r")

    def copy(self):
        with open(self.hist, "w") as f:
            f.write("\n".join(x.text() for x in self.s.lines()))
        self.type("\x18\x19")
        if not os.path.exists(self.clip):
            return None
        with open(self.clip) as f:
            return f.read()

    def marks(self):
        return [x.text() for x in self.s.lines() if x.mark]

    def text(self):
        return [x.text() for x in self.s.lines()]

    def close(self):
        os.close(self.fd)
        shutil.rmtree(self.dir, ignore_errors=True)


class TerminalMarks(unittest.TestCase):
    def shell(self, **kw):
        sh = Shell(**kw)
        self.addCleanup(sh.close)
        return sh

    def both(self, *steps):
        """Run the same steps with and without the module; the screen must match."""
        got = []
        for module in (False, True):
            sh = self.shell(module=module)
            for step in steps:
                step(sh)
            got.append(sh)
        self.assertEqual(got[0].text(), got[1].text())
        return got

    def test_marks_survive_and_screen_is_unchanged(self):
        before, after = self.both(lambda s: s.run("echo one"), lambda s: s.run("echo two"))
        self.assertEqual(before.marks(), [])   # the bug; if this fails, p10k fixed it
        self.assertEqual(after.marks(), ["❯ echo one", "❯ echo two"])

    def test_bottom_of_screen(self):
        _, sh = self.both(lambda s: s.run("seq 40"), lambda s: s.run("echo hi"))
        self.assertEqual(sh.marks(), ["❯ seq 40", "❯ echo hi"])

    def test_top_of_screen(self):
        sh = self.shell()
        sh.type("\x0c")
        sh.run("echo hi")
        self.assertEqual(sh.marks(), ["❯ echo hi"])
        # Terminal scrolls off a row deleted up here, so it has to be blank.
        self.assertFalse([x for x in sh.text() if "╮" in x][1:])   # no stray prompt row

    def test_wrapped_command(self):
        # At 73 and 74 the cursor has just wrapped to column 0 or 1, where Terminal
        # never sets a mark, with or without p10k. The screen must still match.
        for n, marks in ((72, 1), (73, 0), (74, 0), (75, 1), (150, 1)):
            with self.subTest(n=n):
                _, sh = self.both(lambda s: s.run("echo " + "x" * n))
                self.assertEqual(len(sh.marks()), marks)
                self.assertTrue(all(m.startswith("❯ echo xxx") for m in sh.marks()))

    def test_multiline_command(self):
        _, sh = self.both(lambda s: s.run("\x1b[200~echo a\necho b\necho c\x1b[201~"))
        self.assertEqual(sh.marks(), ["❯ echo a"])

    def test_cursor_mid_line_and_interrupt(self):
        _, sh = self.both(lambda s: s.run("echo hi\x01"), lambda s: s.type("junk\x03"),
                          lambda s: s.run("echo two"))
        self.assertEqual(sh.marks(), ["❯ echo hi", "❯ echo two"])

    def test_copy(self):
        sh = self.shell()
        sh.run("echo first")
        sh.run("printf 'a\\n\\nb\\n'")
        self.assertEqual(sh.copy(), "printf 'a\\n\\nb\\n'\na\n\nb")

    def test_copy_variants(self):
        cases = {
            "no output": ("true", "true"),
            "leading space": (" echo hi", "echo hi\nhi"),
            "glob characters": ("echo '[*]'", "echo '[*]'\n[*]"),
            "scrolled": ("seq 40", "seq 40\n" + "\n".join(map(str, range(1, 41)))),
        }
        for name, (cmd, want) in cases.items():
            with self.subTest(name):
                sh = self.shell()
                sh.run(cmd)
                self.assertEqual(sh.copy(), want)

    def test_copy_ignores_empty_prompts_and_pending_input(self):
        sh = self.shell()
        sh.run("echo hi")
        sh.run("")
        sh.type("half-typed")
        self.assertEqual(sh.copy(), "echo hi\nhi")

    def test_copy_leaves_clipboard_alone_when_scrollback_is_gone(self):
        sh = self.shell()
        sh.run("echo hi")
        sh.s.scroll.clear()
        for r in sh.s.rows[:sh.s.r - 1]:
            r.clear()
        self.assertIsNone(sh.copy())
        sh2 = self.shell()
        self.assertIsNone(sh2.copy())   # nothing has run yet


if __name__ == "__main__":
    if not os.path.exists(P10K):
        sys.exit(f"p10k not found at {P10K}")
    unittest.main()
