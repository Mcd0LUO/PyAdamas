"""Standalone verification for P2-08 math_isclose runtime pilot package."""
import ast
from pathlib import Path
import re
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bootstrap"))
import runtime_selfhost as rs  # noqa: E402
import runtime_signatures as signatures  # noqa: E402

MODULE = "math_isclose"
SOURCE = ROOT / "runtime/selfhost/math_isclose.py"
BRIDGE = ROOT / "bootstrap/runtime_selfhost_math_isclose.c"
ORACLE = ROOT / "bootstrap/runtime_selfhost_math_isclose.py"

KERNELS = {
    "rt_math_isclose": ("i", "ffff", (("pa_math_isclose", "iffff"),)),
}
FALLBACKS = ("pa_math_isclose",)
UNCATALOGED = {"pa_math_isclose": "iffff"}
POINTER_KERNELS = set()

PROBE_C = r"""
#include <math.h>
#include <stdint.h>
#include <stdio.h>

extern int64_t kernel_rt_math_isclose(double, double, double, double);

int main(void) {
    struct { double a, b, rel, abs; int64_t want; } cases[] = {
        {1.0, 1.0, 1e-9, 0.0, 1},
        {1.0, 1.0 + 1e-10, 1e-9, 0.0, 1},
        {1.0, 1.1, 0.05, 0.0, 0},
        {0.0, 1e-10, 0.0, 1e-9, 1},
        {-0.0, 0.0, 0.0, 0.0, 1},
        {INFINITY, INFINITY, 1e-9, 0.0, 1},
        {INFINITY, -INFINITY, 1e-9, 0.0, 0},
        {INFINITY, 1e308, 1.0, 1e308, 0},
        {NAN, NAN, 1e-9, 0.0, 0},
        {NAN, 1.0, 1e-9, 0.0, 0},
        {1.0, 1.0, -1e-9, 0.0, -1},
        {1.0, 1.0, 1e-9, -1e-9, -1},
        {1.0, 1.0, NAN, 0.0, 1},
        {1.0, 2.0, NAN, 0.0, 0},
    };
    long n = (long)(sizeof(cases) / sizeof(cases[0]));
    for (long i = 0; i < n; ++i) {
        if (kernel_rt_math_isclose(cases[i].a, cases[i].b, cases[i].rel, cases[i].abs) != cases[i].want)
            return (int)(i + 1);
    }
    printf("%ld\n", n);
    return 0;
}
"""


def check_contract():
    signatures.check_signatures(ROOT, {"pa_math_isclose": ("i", "ffff")})
    funcs = ast.parse(SOURCE.read_text(encoding="ascii")).body
    assert [getattr(f, "name", None) for f in funcs] == ["rt_math_isclose"]
    f = funcs[0]
    assert isinstance(f, ast.FunctionDef) and not f.decorator_list
    assert ast.unparse(f.returns) == "int"
    assert not any(isinstance(n, ast.Call) for n in ast.walk(f))
    assert [ast.unparse(a.annotation) for a in f.args.args] == ["float", "float", "float", "float"]


def build_and_verify():
    check_contract()
    exports = rs.symbols(rs.REFERENCE, "-g", "--defined-only")
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        asm = work / f"{MODULE}.s"
        obj = work / f"{MODULE}.o"
        rs.run(rs.COMPILER, "asm", "-O2", SOURCE.relative_to(ROOT), "-o", asm)
        rs.run("cc", "-c", asm, "-o", obj)
        rows = rs.symbols(obj, "--defined-only")
        sym = rs.select_function(rows, "rt_math_isclose")
        leaf = work / "rt_math_isclose.o"
        rs.run("cc", "-c", "-x", "assembler", "-", "-o", leaf,
               data=rs.leaf_assembly(asm.read_text(), sym, "rt_math_isclose"))
        rs.check_dependencies({r[0] for r in rs.symbols(leaf, "-u")}, "rt_math_isclose")
        rs.run("objcopy", f"--redefine-sym={sym}=kernel_rt_math_isclose",
               "--globalize-symbol=kernel_rt_math_isclose", leaf)

        bridge = work / "bridge.o"
        rs.run("cc", "-std=gnu11", "-Iruntime", "-O2", "-fno-optimize-sibling-calls",
               "-c", BRIDGE, "-o", bridge)
        bridge_imports = sorted({r[0] for r in rs.symbols(bridge, "-u")})

        table = rs.run("objdump", "-t", rs.REFERENCE).splitlines()
        matches = [ln.split() for ln in table if ln.endswith(" pa_math_isclose")]
        assert len(matches) == 1 and matches[0][2:4] == ["F", ".text.pa_math_isclose"] and int(matches[0][0], 16) == 0
        aliases = {"pa_math_isclose": "pilot_pa_math_isclose"}
        base = work / "reference.o"
        rs.run("objcopy", "--add-symbol", "original_pa_math_isclose=.text.pa_math_isclose:0,global,function",
               "--weaken-symbol=pa_math_isclose", rs.REFERENCE, base)
        cand = work / "rt.o"
        rs.run("ld", "-r", "-o", cand, base, bridge, leaf)
        rs.run("objcopy", "--localize-symbol=kernel_rt_math_isclose",
               "--localize-symbol=pilot_pa_math_isclose",
               "--localize-symbol=original_pa_math_isclose", cand)
        assert sorted(r[:2] for r in exports) == sorted(r[:2] for r in rs.symbols(cand, "-g", "--defined-only"))
        assert sorted(rs.symbols(rs.REFERENCE, "-u")) == sorted(rs.symbols(cand, "-u"))
        rs.check_binding(cand, aliases)

        probe_obj = work / "probe.o"
        probe_src = work / "probe.c"
        probe_exe = work / "probe"
        probe_src.write_text(PROBE_C, encoding="ascii")
        rs.run("objcopy", "--globalize-symbol=kernel_rt_math_isclose", cand, probe_obj)
        rs.run("cc", "-std=gnu11", probe_src, probe_obj, "-lm", "-pthread", "-ldl", "-o", probe_exe)
        probe_cases = int(rs.run(probe_exe).strip())

        want = rs.run(sys.executable, "-B", ORACLE)
        for label, rt in (("reference", rs.REFERENCE), ("candidate", cand)):
            for opt in ("-O0", "-O2"):
                exe = work / f"{label}{opt}"
                rs.run(rs.COMPILER, "build", opt, "-o", exe, ORACLE, runtime=rt)
                got = rs.run(exe)
                assert got == want, f"{label} {opt} mismatch:\nGOT:\n{got}\nWANT:\n{want}"
                if label == "candidate":
                    rs.check_binding(exe, aliases)
                    code = rs.run("objdump", "-d", exe)
                    found = False
                    origin = ""
                    for ln in code.splitlines():
                        if ln.endswith(">:"):
                            origin = ln.partition("<")[2][:-2]
                        elif origin == "pa_math_isclose" and "kernel_rt_math_isclose" in ln:
                            found = True
                    assert found, "missing pa_math_isclose -> kernel_rt_math_isclose call"

        print(f"PASS {MODULE}: probe_cases={probe_cases} oracle_lines={len(want.splitlines())} "
              f"bridge_imports={bridge_imports}")


if __name__ == "__main__":
    build_and_verify()
