"""The password on its way from the old service to the new one, and that it is nowhere else"""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock
import fake
import handover
import woist
from cloud import NeedCode, NeedLogin, Temporary, explain

LINUX = handover.in_memory("/dev/shm/x")


class Service(unittest.TestCase):
    def setUp(self):
        for f in (woist.CFG_FILE, woist.STATE_FILE, woist.ACCOUNT_FILE):
            if os.path.exists(f):
                os.remove(f)
        self.notes = []
        p = mock.patch.object(woist, "notify", self.notes.append)
        p.start()
        self.addCleanup(p.stop)
        self.s = fake.service()
        self.s.cfg["mqtt"]["enabled"] = False

    def ask(self, action, **q):
        return self.s.handle(dict(q, action=action))

    def login(self):
        self.ask("login", user="test@example.com", password="richtig")
        self.assertIsNone(self.s.secret, "not before Apple has accepted the code")
        self.ask("code", code="123456")

    def everywhere(self):
        out = json.dumps(self.ask("get"))
        for d, _, files in os.walk(woist.LBHOME):
            for f in files:
                with open(os.path.join(d, f), "rb") as x:
                    out += x.read().decode("utf-8", "replace")
        return out

    def test_kept_in_memory_only(self):
        self.login()
        self.assertEqual((self.s.secret, self.ask("get")["auth"]["renew"]), ("richtig", True))
        self.assertNotIn("richtig", self.everywhere())
        with mock.patch.object(self.s.cloud, "start") as start:
            self.s.restart_cloud()
        self.assertEqual(start.call_args[0][1], "richtig", "another choice of the family does not lose it")

    def test_dropped(self):
        for end in (lambda: self.ask("logout"), lambda: self.s.set_auth("login", "x"), lambda: self.ask("login", user="test@example.com", password="falsch")):
            self.login()
            end()
            self.assertEqual((self.s.secret, self.s.trying), (None, None))
        self.login()
        self.s.set_auth("login", "x", tags=True)
        self.assertEqual(self.s.secret, "richtig", "the tags have an account of their own")
        self.s.cloud.fail = Temporary("x")
        self.s.poll(False)
        self.s.cloud.fail = NeedCode("x")
        self.s.poll(False)
        self.ask("code", code="123456")
        self.assertEqual((self.s.auth["state"], self.s.secret), ("ok", "richtig"))
        self.s.cloud.fail = NeedLogin("x")
        self.s.poll(False)
        self.assertIsNone(self.s.secret)

    def test_only_when_wanted(self):
        with mock.patch.object(handover, "give", return_value=True) as give:
            self.s.end_and_keep()
            self.s.hand_over()                                  # nobody signed in
            self.login()
            self.s.keep = False
            self.s.hand_over()                                  # ordinary end
            give.assert_not_called()
            self.s.end_and_keep()
            self.s.hand_over()
        give.assert_called_once_with(woist.HANDOVER, "test@example.com", "richtig")
        self.assertFalse(self.s.running)

    def test_take_over(self):
        self.login()
        new = fake.service()
        self.assertEqual((new.auth["state"], self.renew(new)), ("ok", False), "the page asks to sign in")
        with mock.patch.object(handover, "take", return_value="richtig") as take:
            new.take_over()
        take.assert_called_once_with(woist.HANDOVER, "test@example.com")
        self.assertTrue(self.renew(new))
        new.secret = None
        new.auth["state"] = "login"
        with mock.patch.object(handover, "take", return_value="richtig"):
            new.take_over()
        self.assertIsNone(new.secret)

    def test_reboot(self):
        """nothing was handed over: tell it at once, but only once until the next sign-in"""
        def start(found=None):
            s = fake.service()
            s.cfg["mqtt"]["enabled"] = False
            with mock.patch.object(handover, "take", return_value=found):
                s.take_over()
            return s
        start()
        self.assertEqual(self.notes, [], "never signed in")
        self.login()
        start("richtig")
        self.assertEqual(self.notes, [])
        s = start()
        self.assertEqual(len(self.notes), 1)
        self.assertIn("neu an", self.notes[0])
        self.assertEqual(s.auth["state"], "ok", "the session still works for a while")
        start()
        self.assertEqual(len(self.notes), 1)
        self.s = s
        self.login()
        start()
        self.assertEqual(len(self.notes), 2)
        s = start()
        s.set_auth("login", "abgelaufen")
        self.assertEqual(len(self.notes), 3)
        start()
        self.assertEqual(len(self.notes), 3, "already known")

    def renew(self, s):
        return s.handle({"action": "get"})["auth"]["renew"]

    def test_text(self):
        from pyicloud import PyiCloudService
        from pyicloud.exceptions import PyiCloudFailedLoginException
        with tempfile.TemporaryDirectory() as t:
            with self.assertRaises(PyiCloudFailedLoginException) as c:      # what the library itself does without a password
                PyiCloudService("test@example.com", None, cookie_directory=t, authenticate=False).authenticate(force_refresh=True)
        self.assertIn("nach einem Neustart", str(explain(c.exception)))
        self.assertIn("lehnt", str(explain(PyiCloudFailedLoginException("Invalid email/password combination."))))

    def test_not_on_a_disk(self):
        with tempfile.TemporaryDirectory() as t:
            m = os.path.join(t, "mounts")
            for text, want in (("tmpfs /dev/shm tmpfs rw 0 0\n", True), ("/dev/sda1 /dev/shm ext4 rw 0 0\n", False), ("/dev/sda1 / ext4 rw 0 0\n", False), ("", False)):
                with open(m, "w") as f:
                    f.write(text)
                self.assertEqual(handover.in_memory("/dev/shm/woist/handover", m), want)
            self.assertFalse(handover.in_memory(os.path.join(t, "x"), m))
            self.assertFalse(handover.give(os.path.join(t, "x"), "a", "b"))
            self.assertEqual(os.listdir(t), ["mounts"])


@unittest.skipUnless(LINUX, "needs /dev/shm")
class Process(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(dir="/dev/shm")
        self.path = os.path.join(self.dir, "handover")
        self.addCleanup(subprocess.run, ["rm", "-rf", self.dir])

    def helper(self):
        r = subprocess.run(["pgrep", "-f", "handover.py " + self.path], capture_output=True, text=True)
        return r.stdout.split()

    def gone(self):
        for _ in range(40):
            if not self.helper():
                return True
            time.sleep(0.1)
        return False

    def test_way(self):
        pw = "gehäim \" \\ 'x'"
        self.assertTrue(handover.give(self.path, "a@example.com", pw))
        self.assertEqual(os.stat(self.path).st_mode & 0o777, 0o600)
        pid = self.helper()[0]
        with open("/proc/%s/smaps" % pid) as f:
            part = f.read().split(self.path)[1]
        self.assertIn("Locked:                4 kB", part, "never in the swap file")
        with open("/proc/%s/cmdline" % pid, "rb") as f, open("/proc/%s/environ" % pid, "rb") as g:
            self.assertNotIn(b"geh", f.read() + g.read().replace(b"HOME", b""))
        self.assertEqual(handover.take(self.path, "a@example.com"), pw)
        self.assertFalse(os.path.exists(self.path))
        self.assertIsNone(handover.take(self.path, "a@example.com"), "only once")
        self.assertTrue(self.gone())

    def test_refused(self):
        handover.give(self.path, "a@example.com", "x")
        self.assertIsNone(handover.take(self.path, "b@example.com"), "another account")
        self.assertFalse(os.path.exists(self.path))
        good = json.dumps({"user": "a", "password": "x"})
        for mode, text, age in ((0o644, good, 0), (0o600, "kaputt", 0), (0o600, good, 1000), (0o600, "", 0)):
            with open(self.path, "w") as f:
                f.write(text)
            os.chmod(self.path, mode)
            os.utime(self.path, (time.time() - age,) * 2)
            self.assertIsNone(handover.take(self.path, "a"))
            self.assertFalse(os.path.exists(self.path))
        other = os.path.join(self.dir, "other")
        with open(other, "w") as f:
            f.write(good)
        os.symlink(other, self.path)
        self.assertIsNone(handover.take(self.path, "a"))
        with open(other) as f:
            self.assertEqual(f.read(), good, "a link is not followed")
        self.assertFalse(handover.give(self.path, "a", "x" * 5000))

    def test_nobody_comes(self):
        code = "import sys; sys.path.insert(0, %r); import handover; handover.MOST_S = 2; handover.hold(%r)" % (woist.BINDIR, self.path)
        p = subprocess.Popen([sys.executable, "-c", code], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        p.stdin.write(b"{}")
        p.stdin.close()
        self.assertEqual(p.stdout.readline(), b"ok\n")
        self.assertTrue(os.path.exists(self.path))
        self.assertEqual(p.wait(10), 0)
        p.stdout.close()
        self.assertFalse(os.path.exists(self.path))

    def test_cannot_lock(self):
        import resource
        limit = lambda: resource.setrlimit(resource.RLIMIT_MEMLOCK, (0, 0))  # noqa: E731
        p = subprocess.run([sys.executable, handover.__file__, self.path], input=b"{}", capture_output=True, preexec_fn=limit)
        self.assertEqual((p.returncode, p.stdout, os.path.exists(self.path)), (1, b"", False), "then no handover")


if __name__ == "__main__":
    unittest.main()
