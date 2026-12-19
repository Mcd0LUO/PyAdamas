from pathlib import Path
import unittest


class VerificationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = Path(__file__).resolve().parents[1]
        ns = {"__name__": "ir_verifier"}
        for part in ("src/shared/facts.py", "src/shared/compare.py", "src/ir/model.py", "src/opt/registry.py"):
            code = (root / part).read_text(encoding="utf-8")
            exec(compile("from __future__ import annotations\n" + code, part, "exec"), ns)
        cls.ir = ns

    def verify(self, body):
        text = "func f0 sample() -> int {\n  slots:\n" + body + "\n}\n"
        mod = self.ir["ir_parse_text"](text)
        self.ir["verify_pass_ir"](mod, "before fold")

    def test_wrong_path(self):
        with self.assertRaisesRegex(ValueError, "non-dominating definition %1"):
            self.verify("bb0 (entry):\n  %0 = const.int 1\n  branch %0, bb1, bb2\nbb1 (yes):\n  %1 = const.int 2\n  jump bb2\nbb2 (join):\n  return %1")

    def test_landing_pad(self):
        with self.assertRaisesRegex(ValueError, "non-dominating definition %1"):
            self.verify("bb0 (entry):\n  eh.begin\n  jump bb1\nbb1 (body):\n  %1 = const.int 2\n  eh.end\n  return %1\nbb2 (land):\n  eh.landing.pad\n  return %1")

    def test_direct_release(self):
        with self.assertRaisesRegex(ValueError, "handler released twice"):
            self.verify("bb0 (entry):\n  %0 = call.rt pa_handler_push()\n  _ = call.direct f1(%0)\n  _ = call.rt pa_handler_free(%0)\n  return %0\n}\nfunc f1 consume(s0:int) -> int {\n  slots: s0=int\nbb0 (entry):\n  %0 = load.slot s0\n  _ = call.rt pa_handler_leave(%0)\n  return %0")
