"""Driver model: request-local tools, without assembling, linking or executing."""

from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock


SRC = Path(__file__).resolve().parents[1] / "src"


class ToolchainTests(unittest.TestCase):
    def setUp(self):
        self.env = {}
        self.driver = d = {}
        for shard in ("backend/abi.py", "driver/base.py", "driver/cli.py", "driver/win.py"):
            path = SRC / shard
            exec(compile(path.read_text(encoding="utf-8"), str(path), "exec"), d)
        d["os"] = SimpleNamespace(name="posix", getenv=Mock(side_effect=self.env.get))
        self.plan = d["ToolchainPlan"]
        self.sysv = d["TARGET_SYSV"].name
        self.win = d["TARGET_WIN64"].name
        self.arm = d["TARGET_AARCH64"].name

    def test_target_switch_and_retry(self):
        d = self.driver
        d["pc_default_target"] = lambda: ""
        d["LowerOptions"] = SimpleNamespace
        d["lower_read_overrides"] = lambda lower: False
        opt = SimpleNamespace(passes="", report=False, strict=False, level="0", opt2=0)
        build = d["BuildContext"](opt)
        build.set_target(self.win)
        first = build.tools
        build.set_target(self.win)
        self.assertIs(build.tools, first)
        build.target = self.arm
        build.set_target(build.target)
        self.assertIsNot(build.tools, first)
        self.assertEqual((first.target, build.tools.target), (self.win, self.arm))

    def test_lazy_assembly_and_link_selection(self):
        getenv = self.driver["os"].getenv
        p = self.plan(self.sysv)
        getenv.assert_not_called()
        key = p.object_key()
        self.assertEqual(p.assembler(), "exec as --64 -c")
        self.assertEqual([c.args[0] for c in getenv.call_args_list],
                         ["PYADAMAS_CC_FLAGS", "PYADAMAS_AS"])
        self.env.update(PYADAMAS_CC="gcc", PYADAMAS_LINKER="lld",
                        PYADAMAS_LINK_PLAN="ld-dir", PYADAMAS_RT_O="rt.o")
        self.assertEqual(key, self.plan(self.sysv).object_key())
        self.assertEqual((p.compiler(), p.linker(), p.link_plan()), ("gcc", "lld", "ld-dir"))
        self.env.clear()
        self.assertFalse(p.default_cc())
        self.assertTrue(self.plan(self.sysv).default_cc())
        self.assertEqual((p.compiler(), p.linker(), p.link_plan()), ("gcc", "lld", "ld-dir"))

    def test_interleaved_assembler_and_flags(self):
        self.env.update(PYADAMAS_CC="gcc", PYADAMAS_CC_FLAGS="-g", PYADAMAS_AS="gas")
        first = self.plan(self.sysv)
        key = first.object_key()
        self.env.update(PYADAMAS_CC="clang", PYADAMAS_CC_FLAGS="")
        other = self.plan(self.sysv)
        self.assertNotEqual(other.object_key(), key)
        self.assertEqual(other.assembler(), "gas --64 -c")
        self.assertEqual((first.assembler(), first.flags()), ("gcc -c", " -g"))
        self.assertEqual(first.object_key(), key)
        self.driver["os"].system = system = Mock(return_value=0)
        build = SimpleNamespace(tools=first, target=first.target)
        self.assertEqual(self.driver["cli_assemble_for"]("mod.s", "mod.o", build), 0)
        system.assert_called_once_with("gcc -c -o 'mod.o' 'mod.s' -g")

    def test_cross_assembler_and_runner(self):
        self.env.update(PYADAMAS_CROSS_CC="mingw", PYADAMAS_ARM64_AS="arm-as",
                        PYADAMAS_CC_FLAGS="-g", PYADAMAS_LINKER="lld")
        win = self.plan(self.win)
        arm = self.plan(self.arm)
        self.assertEqual((win.assembler(), win.runner()), ("mingw -c", "wine"))
        self.assertEqual((arm.assembler(), arm.runner()), ("arm-as", "qemu-aarch64"))
        self.assertEqual((arm.flags(), arm.linker()), ("", ""))
        self.env.update(PYADAMAS_CROSS_CC="new", PYADAMAS_ARM64_CC="unused")
        self.assertEqual(win.compiler(), "mingw")
        self.assertNotEqual(win.object_key(), self.plan(self.win).object_key())
        self.assertEqual(arm.object_key(), self.plan(self.arm).object_key())
        self.driver["os"].name = "nt"
        self.assertEqual(self.plan(self.win).runner(), "")

    def test_runtime_is_lazy_and_request_local(self):
        self.driver["cli_target_find_rt"] = cross = Mock(return_value=("", 1))
        self.driver["cli_find_rt"] = native = Mock(side_effect=["rt.o", "rt_asan.o"])
        win = self.plan(self.win)
        sysv = self.plan(self.sysv)
        win.object_key()
        sysv.object_key()
        cross.assert_not_called()
        native.assert_not_called()
        self.assertEqual(win.runtime(False), ("", 1))
        self.assertEqual(win.runtime(False), ("", 1))
        cross.assert_called_once_with(self.driver["TARGET_WIN64"])
        self.assertEqual(sysv.runtime(False), ("rt.o", 0))
        self.assertEqual(sysv.runtime(True), ("rt_asan.o", 0))


if __name__ == "__main__":
    unittest.main()
