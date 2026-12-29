"""Standalone verification for any_nanbox runtime pilot package."""
import ast
from pathlib import Path
import re
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bootstrap"))
import runtime_selfhost as rs  # noqa: E402
import runtime_signatures as signatures  # noqa: E402

MODULE = "any_nanbox"
SOURCE = ROOT / "runtime/selfhost/any_nanbox.py"
BRIDGE = ROOT / "bootstrap/runtime_selfhost_any_nanbox.c"
ORACLE = ROOT / "bootstrap/runtime_selfhost_any_nanbox.py"

KERNELS = {
    "rt_nb_encode_none": ("i", "ii", (("pa_nanbox_encode_none", "ii"),)),
    "rt_nb_encode_bool": ("i", "iii", (("pa_nanbox_encode_bool", "ii"),)),
    "rt_nb_untag_int": ("i", "u", (
        ("pa_nanbox_int_lenient", "ii"), ("pa_nanbox_untag_value", "ii"))),
    "rt_nb_tag_ptr": ("u", "u", (
        ("pa_nanbox_tagged_ptr", "ip"), ("pa_any_encode_heap", "ip"))),
    "rt_nb_untag_ptr": ("u", "u", (("pa_nanbox_untag_ptr_raw", "pi"),)),
}
FALLBACKS = (
    "pa_nanbox_encode_none", "pa_nanbox_encode_bool", "pa_nanbox_int_lenient",
    "pa_nanbox_untag_value", "pa_nanbox_tagged_ptr", "pa_nanbox_untag_ptr_raw",
    "pa_any_encode_heap",
)
UNCATALOGED = {
    "pa_nanbox_encode_none": "ii",
    "pa_nanbox_encode_bool": "ii",
    "pa_nanbox_int_lenient": "ii",
    "pa_nanbox_untag_value": "ii",
    "pa_nanbox_tagged_ptr": "ip",
    "pa_nanbox_untag_ptr_raw": "pi",
    "pa_any_encode_heap": "ip",
}

PROBE_C = r"""
#include <stdint.h>
#include <stdio.h>

extern int64_t kernel_rt_nb_encode_none(int64_t, int64_t);
extern int64_t kernel_rt_nb_encode_bool(int64_t, int64_t, int64_t);
extern int64_t kernel_rt_nb_untag_int(uint64_t);
extern uint64_t kernel_rt_nb_tag_ptr(uint64_t);
extern uint64_t kernel_rt_nb_untag_ptr(uint64_t);

extern int pa_nanbox_on;
extern int pa_nanbox_int_tag;
extern int pa_nanbox_imm;
extern int64_t pa_nanbox_encode_none(int64_t);
extern int64_t pa_nanbox_encode_bool(int64_t);
extern int64_t pa_nanbox_int_lenient(int64_t);
extern int64_t pa_nanbox_untag_value(int64_t);
extern int64_t pa_nanbox_tagged_ptr(void*);
extern void* pa_nanbox_untag_ptr_raw(int64_t);
extern int64_t pa_any_encode_heap(void*);

int main(void) {
    long cases = 0;
    if (kernel_rt_nb_encode_none(0, 0) != 0) return 1;
    if ((uint64_t)kernel_rt_nb_encode_none(1, 1) != 0xFFFA000000000000ULL) return 2;
    if (kernel_rt_nb_encode_bool(0, 0, 1) != 0) return 3;
    if (kernel_rt_nb_encode_bool(1, 0, 1) != 1) return 4;
    if ((uint64_t)kernel_rt_nb_encode_bool(0, 1, 1) != 0xFFFA000000000001ULL) return 5;
    if ((uint64_t)kernel_rt_nb_encode_bool(1, 1, 1) != 0xFFFA000000000002ULL) return 6;
    cases += 6;

    if (kernel_rt_nb_untag_int(0xFFF900000000002AULL) != 42) return 7;
    if (kernel_rt_nb_untag_int(0xFFF9FFFFFFFFFFFFULL) != -1) return 8;
    if (kernel_rt_nb_untag_int(0xFFF9800000000000ULL) != -(1LL << 47)) return 9;
    if (kernel_rt_nb_untag_int(0xFFF97FFFFFFFFFFFULL) != (1LL << 47) - 1) return 10;
    cases += 4;

    uint64_t ptr = 0x0000555512345678ULL;
    uint64_t tagged = kernel_rt_nb_tag_ptr(ptr);
    if (tagged != 0xFFF8555512345678ULL) return 11;
    if (kernel_rt_nb_untag_ptr(tagged) != ptr) return 12;
    cases += 2;

    pa_nanbox_on = 1; pa_nanbox_int_tag = 1; pa_nanbox_imm = 1;
    if ((uint64_t)pa_nanbox_encode_none(0) != 0xFFFA000000000000ULL) return 13;
    if ((uint64_t)pa_nanbox_encode_bool(1) != 0xFFFA000000000002ULL) return 14;
    if (pa_nanbox_int_lenient((int64_t)0xFFF9FFFFFFFFFFFFULL) != -1) return 15;
    if (pa_nanbox_untag_value((int64_t)0xFFF9000000000007ULL) != 7) return 16;
    if ((uint64_t)pa_nanbox_tagged_ptr((void*)ptr) != tagged) return 17;
    if (pa_nanbox_untag_ptr_raw((int64_t)tagged) != (void*)ptr) return 18;
    if ((uint64_t)pa_any_encode_heap((void*)ptr) != tagged) return 19;
    cases += 7;

    printf("%ld\n", cases);
    return 0;
}
"""


def check_contract():
    rows = {}
    for _, (_, _, publics) in KERNELS.items():
        for public, sig in publics:
            assert UNCATALOGED[public] == sig, (public, sig)
            rows[public] = (sig[0], sig[1:])
    signatures.check_signatures(ROOT, rows)
    funcs = ast.parse(SOURCE.read_text(encoding="ascii")).body
    assert [getattr(f, "name", None) for f in funcs] == list(KERNELS)
    types = {"i": "int", "u": "u64"}
    for f in funcs:
        res, params, _ = KERNELS[f.name]
        assert isinstance(f, ast.FunctionDef) and not f.decorator_list
        assert ast.unparse(f.returns) == types[res]
        assert not any(isinstance(n, ast.Call) for n in ast.walk(f))
        assert [ast.unparse(a.annotation) for a in f.args.args] == [types[c] for c in params]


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
        text = asm.read_text()
        leaves = []
        for name in KERNELS:
            sym = rs.select_function(rows, name)
            leaf = work / f"{name}.o"
            rs.run("cc", "-c", "-x", "assembler", "-", "-o", leaf,
                   data=rs.leaf_assembly(text, sym, name))
            rs.check_dependencies({r[0] for r in rs.symbols(leaf, "-u")}, name)
            target = f"kernel_{name}"
            rs.run("objcopy", f"--redefine-sym={sym}={target}", "--globalize-symbol", target, leaf)
            leaves.append(leaf)

        bridge = work / "bridge.o"
        rs.run("cc", "-std=gnu11", "-Iruntime", "-O2", "-fno-optimize-sibling-calls",
               "-c", BRIDGE, "-o", bridge)
        bridge_imports = sorted({r[0] for r in rs.symbols(bridge, "-u")})

        table = rs.run("objdump", "-t", rs.REFERENCE).splitlines()
        opts = []
        for public in FALLBACKS:
            rs.one_symbol(exports, public, ("T",))
            matches = [ln.split() for ln in table if ln.endswith(" " + public)]
            sec = f".text.{public}"
            assert len(matches) == 1 and matches[0][2:4] == ["F", sec] and int(matches[0][0], 16) == 0, public
            opts.extend(["--add-symbol", f"original_{public}={sec}:0,global,function"])
        aliases = {p: f"pilot_{p}" for p in FALLBACKS}
        base = work / "reference.o"
        rs.run("objcopy", *opts, *(f"--weaken-symbol={p}" for p in aliases), rs.REFERENCE, base)
        cand = work / "rt.o"
        rs.run("ld", "-r", "-o", cand, base, bridge, *leaves)
        priv = [f"kernel_{n}" for n in KERNELS] + list(aliases.values()) + [f"original_{p}" for p in FALLBACKS]
        rs.run("objcopy", *(f"--localize-symbol={s}" for s in priv), cand)
        assert sorted(r[:2] for r in exports) == sorted(r[:2] for r in rs.symbols(cand, "-g", "--defined-only"))
        assert sorted(rs.symbols(rs.REFERENCE, "-u")) == sorted(rs.symbols(cand, "-u"))
        rs.check_binding(cand, aliases)

        probe_obj = work / "probe.o"
        probe_src = work / "probe.c"
        probe_exe = work / "probe"
        probe_src.write_text(PROBE_C, encoding="ascii")
        rs.run("objcopy", *(f"--globalize-symbol=kernel_{n}" for n in KERNELS), cand, probe_obj)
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

        pcode = rs.run("objdump", "-d", probe_exe)
        found = {k for k in KERNELS if f"<kernel_{k}>" in pcode}
        assert found == set(KERNELS), f"missing kernels in disassembly: {set(KERNELS) - found}"

        print(f"PASS {MODULE}: probe_cases={probe_cases} oracle_lines={len(want.splitlines())} "
              f"bridge_imports={bridge_imports}")


if __name__ == "__main__":
    build_and_verify()
