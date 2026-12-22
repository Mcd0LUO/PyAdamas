"""Small negative contracts against production compiler interfaces (no native build)."""

import ast
from pathlib import Path
import sys
import unittest
from unittest.mock import patch


class ArchitectureContracts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        here = Path(__file__).resolve().parent
        with patch.object(sys, "path", [str(here), str(here.parent / "tools"), *sys.path]):
            import module_graph
            import pc_irfast_check
            cls.graph = module_graph
            cls.ns = pc_irfast_check.load_ns()

    def test_nested_dependency_cannot_use_transitive_import(self):
        sources = {
            "base": "LIMIT: int = 1\n",
            "api": "def limit() -> int:\n    return LIMIT\n",
            "use": ("def outer() -> int:\n"
                    "    def inner() -> int:\n        return LIMIT\n"
                    "    return limit() + inner()\n"),
        }
        modules = [self.graph.parse(k, v, ast.parse(v)) for k, v in sources.items()]
        contracts = {"base": {}, "api": {"base": "LIMIT"}, "use": {"api": "limit"}}
        with self.assertRaisesRegex(ValueError, r"use: undeclared import base.LIMIT"):
            self.graph.resolve(modules, contracts, {})
        contracts["use"]["base"] = "LIMIT"
        self.graph.resolve(modules, contracts, {})

    def test_library_named_main_cannot_overwrite_entry_state(self):
        ns = self.ns
        build = ns["BuildContext"](ns["OptOptions"]())
        entry = ns["ModuleContext"](build, "")
        library = ns["ModuleContext"](build, "__main__")
        self.assertEqual(entry.identity.runtime_name, library.identity.runtime_name)
        facts = ns["LoweringFacts"]()
        facts.type_tags = 1
        ns["pc_select_transfer"](entry, facts)
        self.assertEqual(build.tags, 1)
        facts.type_tags, facts.language_gaps = 0, 1
        ns["pc_select_transfer"](library, facts)
        self.assertEqual((build.tags, entry.language_gaps, library.language_gaps), (1, 0, 1))

    def test_ir_roundtrip_cannot_silently_renumber_string_table(self):
        text = ('; globals: 0\nstring #0 = "a\\"b\\n" (pub 1)\n\n'
                "func f0 read() -> str {\n  slots:\nbb0 (entry):\n"
                "  %0 = const.str #0\n  return %0\n}\n\n")
        roundtrip = self.ns["ir_roundtrip_text"]
        self.assertEqual(roundtrip(text), text)
        with self.assertRaisesRegex(ValueError, "non-contiguous string index"):
            roundtrip(text.replace("string #0", "string #1"))

    def test_preserving_cfg_does_not_preserve_recursive_call_summary(self):
        ns = self.ns
        module = ns["ir_parse_text"](
            "func f0 run() -> None {\n  slots:\nbb0 (entry):\n"
            "  _ = call.direct f0()\n  return none\n}\n"
            "func f1 stop() -> None {\n  slots:\nbb0 (entry):\n  return none\n}\n")
        cache = ns["AnalysisManager"]()
        func = module.funcs[0]
        cfg = cache.function(func).normal()
        self.assertEqual(cache.direct_calls(module).recursive, [1, 0])
        func.blocks[0].insts[0] = ns["ir_parse_inst"]("_ = call.direct f1()")
        cache.invalidate(keep_cfg=True)
        self.assertIs(cache.function(func).normal(), cfg)
        graph = cache.direct_calls(module)
        self.assertEqual(graph.callers, [[], [0]])
        self.assertEqual(graph.recursive, [0, 0])

    def test_win64_cannot_reuse_sysv_float_bank(self):
        types = ["int", "float"]
        sysv = self.ns["TargetABI"]("x86_64-sysv")
        win = self.ns["TargetABI"]("x86_64-win64")
        call = self.ns["MachineCall"](win, types)
        call.verify(win, types)
        with self.assertRaisesRegex(ValueError, "ABI or arity mismatch"):
            call.verify(sysv, types)
        call.args[1] = self.ns["MachineCall"](sysv, types).args[1]
        with self.assertRaisesRegex(ValueError, "invalid FP argument"):
            call.verify(win, types)

    def test_alias_cannot_take_same_temporary_after_join(self):
        ns = self.ns
        module = ns["ir_parse_text"](
            "func f0 take() -> None {\n  slots:\nbb0 (entry):\n"
            "  %0 = list.new{}  ; list[int]\n  %1 = mov %0  ; list[int]\n"
            "  _ = call.rt pa_rc_temp(%0)\n  branch %0, bb1, bb2\n"
            "bb1 (yes):\n  _ = call.rt pa_rc_temp_take(%0)\n  jump bb3\n"
            "bb2 (no):\n  _ = call.rt pa_rc_temp_take(%1)\n  jump bb3\n"
            "bb3 (join):\n  return none\n}\n")
        ns["verify_pass_ir"](module, "before fold")
        join = module.funcs[0].blocks[3]
        join.insts.insert(0, ns["ir_parse_inst"]("_ = call.rt pa_rc_temp_take(%1)"))
        with self.assertRaisesRegex(ValueError, "double pa_rc_temp_take"):
            ns["verify_pass_ir"](module, "before fold")


if __name__ == "__main__":
    unittest.main()
