"""Exercise the production C layout classifier and x86 extern call emitter."""

from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch


class FFIChunks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tools = Path(__file__).resolve().parents[1] / "tools"
        with patch.object(sys, "path", [str(tools), *sys.path]):
            import pc_irfast_check
            cls.ns = pc_irfast_check.load_ns()

    def token(self, kinds, *, packed=0, union=0):
        table = self.ns["CDeclarations"]()
        names = [f"v{i}" for i in range(len(kinds))]
        index = self.ns["struct_define_flags"](
            table, "Pair", names, ["int"] * len(kinds), list(kinds), union, packed)
        self.assertEqual(index, 0)
        return self.ns["cabi_struct_code"](table, "Pair")

    def emit(self, tok, count=0):
        st = self.ns["EmitState"](1)
        st.dst_loc = "%rbx"
        st.cv_gen[0] = st.gen
        st.cv_str[0] = "%r12"
        f = SimpleNamespace(nv=1, use_count=[1])
        m = SimpleNamespace(plan=SimpleNamespace(opt2=1))
        ins = SimpleNamespace(rt=tok + "i" * count + tok + "_echo",
                              uses=[-1] * count + [0], dst=0, text="echo")
        self.ns["gen_call_extern"](st, m, f, ins)
        return [line.strip() for line in st.out]

    def test_integer_payloads(self):
        for n in range(1, 17):
            tok = self.token("X" * n)
            self.assertEqual(tok, f"A{n}.0;")
            for count in (0, 6):
                with self.subTest(size=n, preceding_gprs=count):
                    self.check_transfer(n, self.emit(tok, count), count == 6)

    def check_transfer(self, n, code, stack):
        # Model only the integer transfer instructions. Distinct nonzero bytes
        # expose shifts and lost tails; a separate return value tests both directions.
        src = bytes(range(151, 151 + n))
        ret = bytes(range(201, 201 + n))
        dst = bytearray(n)
        regs = {"%r10": -1}
        widths = {"movq": 8, "movl": 4, "movzwl": 2, "movzbl": 1,
                  "movw": 2, "movb": 1}
        for line in code:
            if line == "call echo":
                locs = ["0(%rsp)", "8(%rsp)"] if stack else ["%rdi", "%rsi"]
                for i, pos in enumerate(range(0, n, 8)):
                    self.assertEqual(regs[locs[i]], int.from_bytes(src[pos:pos + 8], "little"))
                    regs[("%rax", "%rdx")[i]] = int.from_bytes(ret[pos:pos + 8], "little")
            elif line == "call pa_struct_new":
                regs = {k: v for k, v in regs.items() if k.endswith("(%rsp)")}
            elif line in ("movq %r12, %r11", "movq %rax, %r11", "movq %r11, %rbx"):
                continue
            elif line == "shlq $16, %r10":
                regs["%r10"] <<= 16
            elif line == "shrq $16, %r10":
                regs["%r10"] >>= 16
            else:
                op, a, b = line.replace(",", "").split()
                width = widths[op]
                mask = (1 << (8 * width)) - 1
                if a.endswith("(%r11)"):
                    pos = int(a.split("(")[0])
                    self.assertLessEqual(pos + width, n)
                    value = int.from_bytes(src[pos:pos + width], "little")
                elif a.startswith("$"):
                    value = int(a[1:])
                else:
                    value = regs["%r10" if a.startswith("%r10") else a] & mask
                if b.endswith("(%r11)"):
                    pos = int(b.split("(")[0])
                    self.assertLessEqual(pos + width, n)
                    dst[pos:pos + width] = value.to_bytes(width, "little")
                elif b == "%r10w":
                    regs["%r10"] = (regs["%r10"] & ~mask) | value
                else:
                    regs["%r10" if b == "%r10d" else b] = value
        self.assertEqual(dst, ret)

    def test_packed_memory(self):
        tok = self.token("xd", packed=1)
        self.assertEqual(tok, "A5.4;")
        self.assertEqual(self.token("xd"), "A8.0;")
        self.assertEqual(self.token("dx", packed=1), "A5.0;")
        head, arg, scalar = self.ns["ext_place"](tok + tok + "i")
        self.assertEqual(head[3:6], [1, 1, 8])
        self.assertEqual(arg[3:5], [0, 1])
        self.assertEqual(scalar[2], 1)
        code = self.emit(tok)
        self.assertLess(code.index("call pa_struct_new"), code.index("call echo"))
        self.assertIn("movq 8(%rsp), %rdi", code)
        self.assertIn("movq %r10, 0(%rsp)", code)
        # A packed four-byte aggregate remains register-sized on Win64.
        small = self.token("xhx", packed=1)
        self.assertEqual(small, "A4.4;")
        win = self.ns["ext_place_abi"](self.ns["ABI_WIN64"], small + small)
        self.assertEqual(win[0][3], 0)
        self.assertEqual(win[1][3], -1)

    def test_merge_classes_and_float_tails(self):
        for kinds in ("if", "fi", "fX", "XF", "FX"):
            self.assertTrue(self.token(kinds, union=1).endswith(".0;"))
        self.assertEqual(self.token("Fd"), "A8.0;")
        self.assertEqual(self.token("Ff", union=1), "A8.1;")
        self.assertEqual(self.token("if"), "A16.2;")
        self.assertEqual(self.token("fi"), "A16.1;")
        code = self.emit(self.token("FFF"))
        self.assertIn("movss 8(%r11), %xmm1", code)
        self.assertIn("movss %xmm0, 8(%r11)", code)

    def test_reject_unclassified_layouts(self):
        self.assertEqual(self.token([]), "")
        self.assertEqual(self.token(["A3_X"]), "")
        self.assertEqual(self.token(["x", "d", "A3_X"], packed=1), "")
        self.assertEqual(self.token(["A20_X"]), "")

    def test_win64_byref_struct_arg_copies_to_caller_stack(self):
        tok = "A24.0;"
        self.assertEqual(self.ns["ext_place_abi"](self.ns["ABI_WIN64"], "vA0.0;"), [])
        plan = self.ns["ext_place_abi"](self.ns["ABI_WIN64"], "v" + tok + "i")
        head, arg, scalar = plan[0], plan[1], plan[2]
        self.assertEqual(head[4], 4)
        self.assertEqual(head[5], 24)
        self.assertEqual(arg, [2, 24, 0, -1, 32, 3])
        self.assertEqual(scalar, [0, 0, 1, -1])
        self.assertEqual(self.ns["ext_out_bytes_abi"](self.ns["ABI_WIN64"], "v" + tok + "i_echo"), 56)
        st = self.ns["EmitState"](1)
        st.abi = self.ns["ABI_WIN64"]
        f = SimpleNamespace(nv=1, use_count=[1])
        m = SimpleNamespace(plan=SimpleNamespace(opt2=1))
        ins = SimpleNamespace(rt="v" + tok + "i_echo", uses=[-1, -1], dst=-1, text="echo")
        self.ns["gen_call_extern"](st, m, f, ins)
        code = [line.strip() for line in st.out]
        self.assertIn("movq $0, %r11", code)
        self.assertIn("movq %r10, 32(%rsp)", code)
        self.assertIn("movq %r10, 40(%rsp)", code)
        self.assertIn("movq %r10, 48(%rsp)", code)
        self.assertIn("leaq 32(%rsp), %rcx", code)


if __name__ == "__main__":
    unittest.main()
