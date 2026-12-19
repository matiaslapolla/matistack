import os
import re
import signal
import socket
import subprocess
import sys
import time
import unittest
from pathlib import Path

from devflow_helpers import Sandbox

from devflow.devserver import parse_ss

DEVFLOW = Path(__file__).resolve().parents[1] / "scripts" / "devflow"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def listening(port: int) -> bool:
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", port)) == 0


class RestartTests(unittest.TestCase):
    def setUp(self):
        self.sb = Sandbox()
        self.port = free_port()
        self.started: list[int] = []

    def tearDown(self):
        for pid in self.started:
            try:
                os.killpg(pid, signal.SIGKILL)
            except OSError:
                pass

    def server_cmd(self) -> str:
        return f"{sys.executable} -m http.server {self.port} --bind 127.0.0.1"

    def restart(self, *args, cmd=None):
        r = self.sb.run(self.sb.tmp, "devserver", "restart", str(self.port), *args, "--", cmd or self.server_cmd())
        m = re.search(r"started pid (\d+)", r.stdout + r.stderr)
        if m:
            self.started.append(int(m.group(1)))
        return r

    def test_kills_the_old_listener_and_waits_for_200(self):
        old = subprocess.Popen(
            self.server_cmd().split(), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True
        )
        self.started.append(old.pid)
        for _ in range(100):
            if listening(self.port):
                break
            time.sleep(0.05)
        r = self.restart("--wait", "20")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn(f"killed {old.pid} on :{self.port}", r.stdout)
        self.assertIsNotNone(old.wait(timeout=5))
        self.assertRegex(r.stdout, rf"ready http://localhost:{self.port}/ 200 in")
        self.assertTrue(listening(self.port))

    def test_free_port_and_server_that_exits(self):
        r = self.restart(cmd="echo boom; exit 3")
        self.assertEqual(r.returncode, 1)
        self.assertIn(f"port {self.port} was free", r.stderr)
        self.assertIn("exited with 3", r.stderr)
        self.assertIn("boom", r.stderr)

    def test_timeout_leaves_the_server_running(self):
        r = self.restart("--wait", "1", cmd="sleep 30")
        self.assertEqual(r.returncode, 1)
        self.assertIn("did not answer 200 in 1s", r.stderr)
        os.kill(self.started[-1], 0)

    def test_needs_a_command(self):
        r = self.sb.run(self.sb.tmp, "devserver", "restart", str(self.port))
        self.assertEqual(r.returncode, 2)

    def test_parse_ss(self):
        out = 'LISTEN 0 511 *:3000 *:* users:(("node",pid=4242,fd=21),("node",pid=4243,fd=21))\n'
        self.assertEqual(parse_ss(out), {4242, 4243})

    def test_source_never_kills_by_name(self):
        for f in DEVFLOW.glob("*.py"):
            self.assertNotIn("pkill", f.read_text(), f.name)


if __name__ == "__main__":
    unittest.main()
