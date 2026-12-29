"""Standalone verification for itertools_core runtime pilot package."""
import ast
from pathlib import Path
import re
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bootstrap"))
import runtime_selfhost as rs  # noqa: E402
import runtime_signatures as signatures  # noqa: E402

MODULE = "itertools_core"
SOURCE = ROOT / "runtime/selfhost/itertools_core.py"
BRIDGE = ROOT / "bootstrap/runtime_selfhost_itertools_core.c"
ORACLE = ROOT / "bootstrap/runtime_selfhost_itertools_core.py"

KERNELS = {
    "rt_iter_odometer_next": ("i", "mqi", (("pa_itertools_product", "ppii"),)),
    "rt_iter_comb_next": ("i", "miii", (
        ("pa_itertools_combinations", "ppii"),
        ("pa_itertools_combinations_wr", "ppii"),
    )),
    "rt_iter_perm_next": ("i", "mii", (("pa_itertools_permutations", "ppii"),)),
    "rt_iter_accum_i64": ("i", "qioi", (("pa_itertools_accumulate", "ppi"),)),
    "rt_iter_accum_f64": ("i", "giri", (("pa_itertools_accumulate", "ppi"),)),
}
FALLBACKS = (
    "pa_itertools_product",
    "pa_itertools_permutations",
    "pa_itertools_combinations",
    "pa_itertools_combinations_wr",
    "pa_itertools_accumulate",
)
UNCATALOGED = {
    "pa_itertools_product": "ppii",
    "pa_itertools_permutations": "ppii",
    "pa_itertools_combinations": "ppii",
    "pa_itertools_combinations_wr": "ppii",
    "pa_itertools_accumulate": "ppi",
}
POINTER_KERNELS = set(KERNELS)

PROBE_C = r"""
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>

extern int64_t kernel_rt_iter_odometer_next(int64_t*, const int64_t*, int64_t);
extern int64_t kernel_rt_iter_comb_next(int64_t*, int64_t, int64_t, int64_t);
extern int64_t kernel_rt_iter_perm_next(int64_t*, int64_t, int64_t);
extern int64_t kernel_rt_iter_accum_i64(const int64_t*, int64_t, int64_t*, int64_t);
extern int64_t kernel_rt_iter_accum_f64(const double*, int64_t, double*, int64_t);

int main(void) {
    long page = sysconf(_SC_PAGESIZE);
    if (page <= 0) return 1;
    uint8_t* mem = mmap(NULL, 7 * page, PROT_NONE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (mem == MAP_FAILED) return 1;
    uint8_t* ro = mem + page;
    uint8_t* rw = mem + 3 * page;
    uint8_t* ow = mem + 5 * page;
    if (mprotect(ro, page, PROT_READ | PROT_WRITE) ||
        mprotect(rw, page, PROT_READ | PROT_WRITE) ||
        mprotect(ow, page, PROT_READ | PROT_WRITE)) return 2;

    long cases = 0;
    int64_t* lens = (int64_t*)(ro + page - 2 * 8);
    lens[0] = 2; lens[1] = 2;
    int64_t* idx = (int64_t*)(rw + page - 2 * 8);
    idx[0] = 0; idx[1] = 0;
    int count = 1;
    while (kernel_rt_iter_odometer_next(idx, lens, 2)) ++count;
    if (count != 4) return 3;
    cases += 1;

    int64_t* comb = (int64_t*)(rw + page - 2 * 8);
    comb[0] = 0; comb[1] = 1;
    count = 1;
    while (kernel_rt_iter_comb_next(comb, 4, 2, 0)) ++count;
    if (count != 6) return 4;
    comb[0] = 0; comb[1] = 0;
    count = 1;
    while (kernel_rt_iter_comb_next(comb, 3, 2, 1)) ++count;
    if (count != 6) return 5;
    cases += 2;

    int64_t* perm = (int64_t*)(rw + page - 4 * 8);
    for (int i = 0; i < 4; ++i) perm[i] = i;
    count = 1;
    while (kernel_rt_iter_perm_next(perm, 4, 2)) ++count;
    if (count != 12) return 6;
    cases += 1;

    int64_t* src = (int64_t*)(ro + page - 4 * 8);
    src[0] = 1; src[1] = 2; src[2] = 3; src[3] = 4;
    int64_t* dst = (int64_t*)(ow + page - 4 * 8);
    if (kernel_rt_iter_accum_i64(src, 4, dst, 4) != 4) return 7;
    if (dst[0] != 1 || dst[1] != 3 || dst[2] != 6 || dst[3] != 10) return 8;
    if (kernel_rt_iter_accum_i64(src, 4, dst, 3) != -1) return 9;
    double* fsrc = (double*)(ro + page - 3 * 8);
    fsrc[0] = 1.5; fsrc[1] = -0.5; fsrc[2] = 2.0;
    double* fdst = (double*)(ow + page - 3 * 8);
    if (kernel_rt_iter_accum_f64(fsrc, 3, fdst, 3) != 3) return 10;
    if (fdst[0] != 1.5 || fdst[1] != 1.0 || fdst[2] != 3.0) return 11;
    cases += 5;

    printf("%ld\n", cases);
    return 0;
}
"""


def check_borrowed(f, params):
    if "o" in params and (params.count("o") != 1 or not params.endswith("oi")):
        raise ValueError("expected one word output pointer followed by capacity")
    if "m" in params and params.count("m") != 1:
        raise ValueError("expected one read-write word pointer")
    if "r" in params and params.count("r") != 1:
        raise ValueError("expected one read-write float pointer")
    stores = {node.targets[0] for node in ast.walk(f)
              if isinstance(node, ast.Assign) and len(node.targets) == 1}
    pointers = {a.arg: t for a, t in zip(f.args.args, params) if t in "qomgr"}
    for node in ast.walk(f):
        if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name):
            mode = pointers.get(node.value.id)
            if mode == "o":
                assert node in stores and not isinstance(node.slice, ast.Slice)
            elif mode in ("m", "r"):
                assert not isinstance(node.slice, ast.Slice) and isinstance(node.ctx, (ast.Load, ast.Store))
            else:
                assert isinstance(node.ctx, ast.Load)
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.Name) and child.id in pointers:
                assert isinstance(node, ast.Subscript) and node.value is child


def check_contract():
    rows = {}
    for _, (_, _, publics) in KERNELS.items():
        for public, sig in publics:
            assert UNCATALOGED[public] == sig, (public, sig)
            rows[public] = (sig[0], sig[1:])
    signatures.check_signatures(ROOT, rows)
    funcs = ast.parse(SOURCE.read_text(encoding="ascii")).body
    assert [getattr(f, "name", None) for f in funcs] == list(KERNELS)
    types = {"i": "int", "q": "ptr[int]", "o": "ptr[int]", "m": "ptr[int]",
             "g": "ptr[float]", "r": "ptr[float]"}
    for f in funcs:
        res, params, _ = KERNELS[f.name]
        assert isinstance(f, ast.FunctionDef) and not f.decorator_list
        assert ast.unparse(f.returns) == types[res]
        assert not any(isinstance(n, ast.Call) for n in ast.walk(f))
        assert [ast.unparse(a.annotation) for a in f.args.args] == [types[c] for c in params]
        check_borrowed(f, params)


def extract_leaf(text, symbol, name):
    begin = f"\t.type {symbol}, @function\n"
    end = f"\t.size {symbol}, .-{symbol}\n"
    assert text.count(begin) == 1 and text.count(end) == 1
    body, sep, _ = text.partition(begin)[2].partition(end)
    assert sep and body.startswith(symbol + ":\n") and "\t.type " not in body
    for call in re.findall(r"^\s*callq?\s+([^\s]+)", body, re.MULTILINE):
        assert call in {"pa_recursion_guard", "pa_raise"}, f"not a leaf: {symbol} calls {call}"
    files = [ln for ln in text.splitlines() if ln.startswith("\t.file ")]
    section = '\t.section .data.rel.ro,"aw",@progbits\n'
    assert text.startswith(section) and section in text[len(section):]
    data = section + text[len(section):].partition(section)[0]
    masks = re.findall(r"([.]Lscanmask[0-9]+)\(%rip\)", body)
    assert len(masks) <= 1
    if masks:
        label = masks[0]
        blocks = re.findall(rf"^{re.escape(label)}:\n((?:\t[.]quad 0x[0-9a-fA-F]+\n)+)\t[.]popsection$",
                            text, re.MULTILINE)
        assert len(blocks) == 1
        data += f".section .rodata\n.align 8\n{label}:\n{blocks[0]}"
    return "\n".join([*files, data, ".text", ".p2align 5", begin + body + end,
                      '.section .note.GNU-stack,"",@progbits', ""])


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
            old_ptr = name in rs.POINTER_KERNELS
            old_guard = rs.CALL_GUARDS.get(name)
            try:
                rs.POINTER_KERNELS.add(name)
                rs.CALL_GUARDS[name] = {"pa_raise"}
                rs.run("cc", "-c", "-x", "assembler", "-", "-o", leaf,
                       data=extract_leaf(text, sym, name))
                rs.check_dependencies({r[0] for r in rs.symbols(leaf, "-u")}, name)
            finally:
                if not old_ptr:
                    rs.POINTER_KERNELS.discard(name)
                if old_guard is None:
                    rs.CALL_GUARDS.pop(name, None)
                else:
                    rs.CALL_GUARDS[name] = old_guard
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
        need = {
            ("kernel_rt_iter_odometer_next", "pa_itertools_product"),
            ("kernel_rt_iter_perm_next", "pa_itertools_permutations"),
            ("kernel_rt_iter_comb_next", "pa_itertools_combinations"),
            ("kernel_rt_iter_comb_next", "pa_itertools_combinations_wr"),
            ("kernel_rt_iter_accum_i64", "pa_itertools_accumulate"),
            ("kernel_rt_iter_accum_f64", "pa_itertools_accumulate"),
        }
        origin = ""
        for ln in pcode.splitlines():
            if ln.endswith(">:"):
                origin = ln.partition("<")[2][:-2]
            elif "call" in ln:
                m = re.search(r"\bcallq?\s+[0-9a-f]+ <(\w+)>", ln)
                if m:
                    need.discard((m[1], origin))
        assert not need, f"missing wrapper->kernel calls: {need}"

        print(f"PASS {MODULE}: probe_cases={probe_cases} oracle_lines={len(want.splitlines())} "
              f"bridge_imports={bridge_imports}")


if __name__ == "__main__":
    build_and_verify()
