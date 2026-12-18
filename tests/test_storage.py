#!/usr/bin/env python3
"""Tests src/storage.py without hardware: python3 -m unittest discover -s tests"""
import importlib.util, os, struct, sys, tempfile, unittest

s = importlib.util.spec_from_file_location(
    "storage", os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "src", "storage.py"))
sp = importlib.util.module_from_spec(s)
s.loader.exec_module(sp)
sp.log = lambda *a: None


class FakeRpmb:
    def __init__(self, sequence):
        self.sequence = sequence

    def send(self, secure, normal, read):
        self.sequence.append(("rpmb", len(secure), len(normal)))
        return bytes(read)


def rpmb(kind, secure):
    r = sp.Rpmb.frame(kind)
    e = sp.Rpmb.frame(sp.R_RESULT)
    return struct.pack("<IIII", 512 if secure else 0, 512, 512, 0) + (r + e if secure else r)


class Test(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.addCleanup(self.t.cleanup)
        os.mkdir(self.t.name + "/persist")
        with open(self.t.name + "/persist/0", "wb") as f:
            f.write(b"old" * 100)
        self.sequence = []

    def service(self, real):
        d = sp.Service(self.t.name, real, FakeRpmb(self.sequence))
        self.assertEqual(d.handle(sp.OPEN, 0, struct.pack("<I", 1) + b"persist/0"), (sp.OK, struct.pack("<I", 1)))
        return d

    def content(self):
        with open(self.t.name + "/persist/0", "rb") as f:
            return f.read()

    def test_dry_run_changes_nothing(self):
        d, before = self.service(False), self.content()
        self.assertEqual(d.handle(sp.WRITE, 4, struct.pack("<QII", 0, 1, 0) + b"NEW"), (sp.OK, b""))
        self.assertEqual(d.handle(sp.READ, 0, struct.pack("<IIQ", 1, 3, 0)), (sp.OK, b"NEW"))
        self.assertEqual(d.handle(sp.RPMB, 2, rpmb(sp.R_WRITE, True))[0], sp.GENERIC)
        self.assertEqual(self.content(), before)
        self.assertEqual(self.sequence, [])

    def test_never_the_key(self):
        for real in (False, True):
            d = self.service(real)
            self.assertEqual(d.handle(sp.RPMB, 0, rpmb(sp.R_KEY, True))[0], sp.GENERIC)
            self.assertEqual(d.handle(sp.RPMB, 0, rpmb(sp.R_KEY, False))[0], sp.GENERIC)
        self.assertEqual(self.sequence, [])

    def test_reading_always(self):
        self.assertEqual(self.service(False).handle(sp.RPMB, 0, rpmb(sp.R_READ, False))[0], sp.OK)

    def test_files_synced_before_the_rpmb(self):
        d = self.service(True)
        d.files["persist/0"].sync = lambda: self.sequence.append("synced")
        d.handle(sp.WRITE, 0, struct.pack("<QII", 0, 1, 0) + b"NEW")
        self.assertEqual(d.handle(sp.RPMB, 2, rpmb(sp.R_WRITE, True))[0], sp.OK)
        self.assertEqual(self.sequence, ["synced", ("rpmb", 512, 512)])
        self.assertEqual(self.content()[:3], b"NEW")

    def test_names(self):
        d = self.service(True)
        for n in (b"/etc/passwd", b"../x", b"persist/../../x", b""):
            with self.assertRaises(PermissionError):
                d.handle(sp.OPEN, 0, struct.pack("<I", 1) + n)

    def test_new_file(self):
        d = self.service(True)
        self.assertEqual(d.handle(sp.OPEN, 0, struct.pack("<I", 1) + b"0")[0], sp.OK)
        self.assertTrue(os.path.exists(self.t.name + "/0"))
        self.assertEqual(d.handle(0x1E, 0, b""), (sp.OK, b""))
        self.assertEqual(d.handle(0x1A, 0, b"")[0], sp.UNIMPL)

    def test_default_is_dry_run(self):
        seen = []

        class Stub:
            def __init__(self, data, real):
                seen.append((data, real))
                self.totals = {}

            def run(self):
                pass

        saved = sp.Service, sys.argv
        try:
            sp.Service = Stub
            sys.argv = ["storage.py", "service", "--data", "/nonexistent"]
            sp.main()
            sys.argv = ["storage.py", "service", "--data", "/nonexistent", "--real"]
            sp.main()
        finally:
            sp.Service, sys.argv = saved
        self.assertEqual(seen, [("/nonexistent", False), ("/nonexistent", True)])


if __name__ == "__main__":
    unittest.main()
