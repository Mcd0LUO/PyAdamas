"""Resident driver protocol: no implicit retries or cross-entry reuse."""
from pathlib import Path
import sys
import tempfile
import unittest

from resident_build import Supervisors


class TestWorkers(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        self.driver = self.work/"driver"
        self.driver.write_text(f"#!{sys.executable}\n" + "\n".join([
            "import sys, os",
            "failed = False",
            "for req in sys.stdin:",
            "    opt, src, exe = req.rstrip().split(chr(9))",
            "    if src == 'lost': sys.exit(0)",
            "    if src == 'timeout': sys.stdout.write('1'); sys.stdout.flush(); sys.stdin.readline()",
            "    if src == 'bad': failed = True; print('rejected', file=sys.stderr)",
            "    print(2 if src == 'bad' else 0, flush=True)",
            "sys.exit(int(failed))",
        ]))
        self.driver.chmod(0o755)

    def test_link_plan_rejects_unfamiliar_driver(self):
        import link_plan
        flags = "/bin/collect2 --build-id --eh-frame-hdr -pie -o result -fuse-ld=lld --threads=1 sample.o rt.o -lc"
        before, after = link_plan.split_arguments(flags,"sample.o","result")
        self.assertIn("-pie", before)
        self.assertNotIn("result", before)
        self.assertEqual(after, ["rt.o", "-lc"])
        for trace in ("", flags.replace("-pie", ""), flags+" sample.o", flags+" @other"):
            with self.assertRaises(ValueError):
                link_plan.split_arguments(trace,"sample.o","result")

    def test_reuse_and_separation(self):
        second = self.work/"other"
        second.symlink_to(self.driver)
        with Supervisors(self.work) as pool:
            for src in ("ok", "bad", "ok"):
                rc, err, timeout = pool.build(self.driver, {}, 0, src, "out", 5)
                self.assertEqual((rc, err.strip(), timeout), (2, "rejected", False) if src == "bad" else (0, "", False))
            pool.build(self.driver, {"FLAGS":"b"}, 0, "ok", "out", 5)
            pool.build(second, {}, 0, "ok", "out", 5)
        self.assertEqual(pool.stats, {"starts":3, "requests":5})

    def test_partial_and_lost_response(self):
        with Supervisors(self.work) as pool:
            self.assertTrue(pool.build(self.driver, {}, 0, "timeout", "out", 0.3)[2])
            self.assertEqual(pool.build(self.driver, {}, 0, "lost", "out", 5)[0], 125)
            self.assertEqual(pool.build(self.driver, {}, 0, "ok", "out", 5)[0], 0)
        self.assertEqual(pool.stats, {"starts":3, "requests":1})


if __name__ == "__main__":
    unittest.main()
