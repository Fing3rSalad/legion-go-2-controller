"""Linux pipe tests. Only a disposable child can be signalled. No D-Bus calls."""
import ast
import os
from pathlib import Path
import select
import subprocess
import sys
import unittest


@unittest.skipUnless(sys.platform == "linux", "requires Linux pidfd and epoll")
class Recovery(unittest.TestCase):
    def setUp(self):
        source = (Path(__file__).resolve().parents[1] / "backend/overlay_guard.py").read_text(encoding="utf8")
        tree = ast.parse(source)
        code = next(ast.literal_eval(n.value) for n in tree.body if isinstance(n, ast.Assign)
                    and getattr(n.targets[0], "id", None) == "RECOVERY")
        # Replace busctl with a log of its arguments.
        code = code.split("cmd = ")[0] + "print('restore', *args, restore_mode)"
        self.worker = subprocess.Popen([sys.executable, "-IS", "-c", "import time;time.sleep(20)"])
        self.addCleanup(self.worker.wait)
        self.addCleanup(self.worker.kill)
        fds = [os.pidfd_open(self.worker.pid)]
        self.writes = []
        for _ in range(3):
            r, w = os.pipe()
            fds.append(r)
            self.writes.append(w)
            self.addCleanup(os.close, w)
        for fd in fds:
            self.addCleanup(os.close, fd)
        self.helper = subprocess.Popen([sys.executable, "-IBSu", "-c", code, *map(str, fds),
            "0", ":1.2", "/test", "example"], pass_fds=fds, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self.addCleanup(self.helper.__exit__, None, None, None)
        self.addCleanup(self.helper.kill)

    def probe(self, i):
        os.write(self.writes[i], b"x")
        self.assertTrue(select.select([self.helper.stdout], [], [], 2)[0])
        self.assertEqual(self.helper.stdout.read(1), b"?")

    def check_restore(self):
        self.assertEqual(self.helper.wait(8), 0)
        self.assertEqual(self.helper.stdout.read(), b"restore :1.2 /test example InterceptMode 0\n")

    def test_exit(self):
        self.worker.kill()
        self.check_restore()

    def test_eof(self):
        self.helper.stdin.close()
        self.check_restore()

    def test_blocked(self):
        self.probe(1)
        self.check_restore()
        self.assertEqual(self.worker.wait(1), -9)

    def test_disarm(self):
        for i in range(3):
            self.probe(i)
            self.helper.stdin.write(b"A")
            self.helper.stdin.flush()
        self.assertEqual(self.helper.communicate(b"D", timeout=2)[0], b"")
        self.assertIsNone(self.worker.poll())


if __name__ == "__main__":
    unittest.main()
