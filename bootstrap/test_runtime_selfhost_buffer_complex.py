"""Standalone verification for P2-06 buffer_complex runtime pilot package."""
import ast
from pathlib import Path
import re
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bootstrap"))
import runtime_selfhost as rs  # noqa: E402
import runtime_signatures as signatures  # noqa: E402

MODULE = "buffer_complex"
SOURCE = ROOT / "runtime/selfhost/buffer_complex.py"
BRIDGE = ROOT / "bootstrap/runtime_selfhost_buffer_complex.c"
ORACLE = ROOT / "bootstrap/runtime_selfhost_buffer_complex.py"

KERNELS = {
    "rt_buffer_get_i64": ("i", "qi", (("pa_buffer_get_i64", "ipi"),)),
    "rt_buffer_set_i64": ("i", "mii", (("pa_buffer_set_i64", "vpii"),)),
    "rt_buffer_get_f64": ("f", "gi", (("pa_buffer_get_f64", "fpi"),)),
    "rt_buffer_set_f64": ("i", "rif", (("pa_buffer_set_f64", "vpif"),)),
    "rt_buffer_get_i32": ("i", "zi", (("pa_buffer_get_i64", "ipi"), ("pa_buffer_get_f64", "fpi"))),
    "rt_buffer_get_u32": ("i", "zi", (("pa_buffer_get_i64", "ipi"), ("pa_buffer_get_f64", "fpi"))),
    "rt_buffer_set_u32": ("i", "xii", (("pa_buffer_set_i64", "vpii"), ("pa_buffer_set_f64", "vpif"))),
    "rt_complex_component": ("f", "iffffi", (
        ("pa_complex_add", "ppp"),
        ("pa_complex_sub", "ppp"),
        ("pa_complex_mul", "ppp"),
        ("pa_complex_div", "ppp"),
        ("pa_complex_neg", "pp"),
        ("pa_complex_conj", "pp"),
    )),
    "rt_complex_eq": ("i", "ffff", (("pa_complex_eq", "ipp"),)),
    "rt_complex_truth": ("i", "ff", (("pa_complex_truth", "ip"),)),
}
FALLBACKS = (
    "pa_buffer_get_i64",
    "pa_buffer_set_i64",
    "pa_buffer_get_f64",
    "pa_buffer_set_f64",
    "pa_complex_add",
    "pa_complex_sub",
    "pa_complex_mul",
    "pa_complex_div",
    "pa_complex_neg",
    "pa_complex_conj",
    "pa_complex_eq",
    "pa_complex_truth",
)
POINTER_KERNELS = {k for k, (_, args, _) in KERNELS.items() if any(c in args for c in "pqwomgxrz")}

PROBE_C = r"""
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>

extern int64_t kernel_rt_buffer_get_i64(const int64_t*, int64_t);
extern int64_t kernel_rt_buffer_set_i64(int64_t*, int64_t, int64_t);
extern double kernel_rt_buffer_get_f64(const double*, int64_t);
extern int64_t kernel_rt_buffer_set_f64(double*, int64_t, double);
extern int64_t kernel_rt_buffer_get_i32(const uint32_t*, int64_t);
extern int64_t kernel_rt_buffer_get_u32(const uint32_t*, int64_t);
extern int64_t kernel_rt_buffer_set_u32(uint32_t*, int64_t, int64_t);
extern double kernel_rt_complex_component(int64_t, double, double, double, double, int64_t);
extern int64_t kernel_rt_complex_eq(double, double, double, double);
extern int64_t kernel_rt_complex_truth(double, double);

extern void* pa_buffer_new(int64_t, int64_t);
extern int64_t pa_buffer_get_i64(void*, int64_t);
extern void pa_buffer_set_i64(void*, int64_t, int64_t);
extern double pa_buffer_get_f64(void*, int64_t);
extern void pa_buffer_set_f64(void*, int64_t, double);

static int same_bits(double a, double b) {
    uint64_t x, y;
    memcpy(&x, &a, sizeof x);
    memcpy(&y, &b, sizeof y);
    return x == y;
}

int main(void) {
    long page = sysconf(_SC_PAGESIZE);
    if (page <= 0) return 1;
    uint8_t* mem = mmap(NULL, 5 * page, PROT_NONE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (mem == MAP_FAILED) return 1;
    uint8_t* data_page = mem + page;
    if (mprotect(data_page, page, PROT_READ | PROT_WRITE)) return 2;

    long cases = 0;
    /* Guard-page checks on 8-byte int64 and double buffer kernels. */
    int64_t* id = (int64_t*)(data_page + page - 8 * 8);
    for (int i = 0; i < 8; ++i) {
        int64_t val = (int64_t)i * 1000000000000LL - 7;
        if (kernel_rt_buffer_set_i64(id, i, val) != 1) return 3;
        if (kernel_rt_buffer_get_i64(id, i) != val) return 4;
        ++cases;
    }
    double* fd = (double*)(data_page + page - 8 * 8);
    double vals[] = {0.0, -0.0, 1.5, -2.75, 1e100, 1e-100, INFINITY, -INFINITY};
    for (int i = 0; i < 8; ++i) {
        if (kernel_rt_buffer_set_f64(fd, i, vals[i]) != 1) return 5;
        if (!same_bits(kernel_rt_buffer_get_f64(fd, i), vals[i])) return 6;
        ++cases;
    }

    /* Wrapper checks for elem_kind 0/1/2 (all kernels) plus negative indexing and sign-extension. */
    void* b0 = pa_buffer_new(4, 0);
    pa_buffer_set_i64(b0, -1, 42);
    if (pa_buffer_get_i64(b0, 3) != 42) return 7;
    pa_buffer_set_f64(b0, -2, -3.25);
    if (!same_bits(pa_buffer_get_f64(b0, 2), -3.25)) return 8;
    void* b1 = pa_buffer_new(3, 1);
    pa_buffer_set_i64(b1, -1, -123456);
    if (pa_buffer_get_i64(b1, 2) != -123456) return 9;
    pa_buffer_set_f64(b1, 0, -7.0);
    if (!same_bits(pa_buffer_get_f64(b1, 0), -7.0)) return 9;
    void* b2 = pa_buffer_new(3, 2);
    pa_buffer_set_f64(b2, -1, 2.5);
    if (!same_bits(pa_buffer_get_f64(b2, 2), 2.5)) return 10;
    double neg_f = -1.25;
    int64_t neg_bits;
    memcpy(&neg_bits, &neg_f, sizeof neg_bits);
    pa_buffer_set_i64(b2, 0, neg_bits);
    if (pa_buffer_get_i64(b2, 0) != neg_bits) return 10;
    cases += 6;

    /* Complex bit-pattern parity against exact C expressions. */
    double ar = 3.5, ai = -2.25, br = -1.5, bi = 4.0;
    double d = br * br + bi * bi;
    if (!same_bits(kernel_rt_complex_component(0, ar, ai, br, bi, 0), ar + br)) return 11;
    if (!same_bits(kernel_rt_complex_component(0, ar, ai, br, bi, 1), ai + bi)) return 12;
    if (!same_bits(kernel_rt_complex_component(1, ar, ai, br, bi, 0), ar - br)) return 13;
    if (!same_bits(kernel_rt_complex_component(1, ar, ai, br, bi, 1), ai - bi)) return 14;
    if (!same_bits(kernel_rt_complex_component(2, ar, ai, br, bi, 0), ar * br - ai * bi)) return 15;
    if (!same_bits(kernel_rt_complex_component(2, ar, ai, br, bi, 1), ar * bi + ai * br)) return 16;
    if (!same_bits(kernel_rt_complex_component(3, ar, ai, br, bi, 0), (ar * br + ai * bi) / d)) return 17;
    if (!same_bits(kernel_rt_complex_component(3, ar, ai, br, bi, 1), (ai * br - ar * bi) / d)) return 18;
    if (!same_bits(kernel_rt_complex_component(4, ar, ai, 0.0, 0.0, 0), -ar)) return 19;
    if (!same_bits(kernel_rt_complex_component(4, ar, ai, 0.0, 0.0, 1), -ai)) return 20;
    if (!same_bits(kernel_rt_complex_component(5, ar, ai, 0.0, 0.0, 0), ar)) return 21;
    if (!same_bits(kernel_rt_complex_component(5, ar, ai, 0.0, 0.0, 1), -ai)) return 22;
    if (kernel_rt_complex_eq(0.0, -0.0, -0.0, 0.0) != 1) return 23;
    if (kernel_rt_complex_eq(NAN, 0.0, NAN, 0.0) != 0) return 24;
    if (kernel_rt_complex_truth(-0.0, 0.0) != 0) return 25;
    if (kernel_rt_complex_truth(0.0, NAN) != 1) return 26;
    cases += 16;

    printf("%ld\n", cases);
    return 0;
}
"""


def check_borrowed(f, params):
    pointers = {a.arg: t for a, t in zip(f.args.args, params) if t in "pqwomgxrz"}
    for node in ast.walk(f):
        if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name):
            mode = pointers.get(node.value.id)
            if mode in ("m", "x", "r"):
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
            assert rs.runtime_entry(public).signature == sig, (public, sig)
            rows[public] = (sig[0], sig[1:])
    signatures.check_signatures(ROOT, rows)
    funcs = ast.parse(SOURCE.read_text(encoding="ascii")).body
    assert [getattr(f, "name", None) for f in funcs] == list(KERNELS)
    types = {"i": "int", "f": "float", "u": "u64", "p": "ptr[u8]", "w": "ptr[u8]",
             "q": "ptr[int]", "o": "ptr[int]", "m": "ptr[int]", "g": "ptr[float]",
             "x": "ptr[u32]", "r": "ptr[float]", "z": "ptr[u32]"}
    for f in funcs:
        res, params, _ = KERNELS[f.name]
        assert isinstance(f, ast.FunctionDef) and not f.decorator_list
        assert ast.unparse(f.returns) == types[res]
        assert not any(isinstance(n, ast.Call) for n in ast.walk(f))
        assert [ast.unparse(a.annotation) for a in f.args.args] == [types[c] for c in params]
        if any(c in params for c in "pqwomgxrz"):
            check_borrowed(f, params)


def extract_leaf(text, symbol, name):
    begin = f"\t.type {symbol}, @function\n"
    end = f"\t.size {symbol}, .-{symbol}\n"
    assert text.count(begin) == 1 and text.count(end) == 1
    body, sep, _ = text.partition(begin)[2].partition(end)
    assert sep and body.startswith(symbol + ":\n") and "\t.type " not in body
    allowed_calls = {"pa_recursion_guard"} | ({"pa_raise"} if name in POINTER_KERNELS else set())
    for call in re.findall(r"^\s*callq?\s+([^\s]+)", body, re.MULTILINE):
        assert call in allowed_calls, f"not a leaf: {symbol} calls {call}"
    files = [ln for ln in text.splitlines() if ln.startswith("\t.file ")]
    data = ""
    if name in POINTER_KERNELS:
        section = '\t.section .data.rel.ro,"aw",@progbits\n'
        assert text.startswith(section) and section in text[len(section):]
        data = section + text[len(section):].partition(section)[0]
        masks = re.findall(r"([.]Lscanmask[0-9]+)\(%rip\)", body)
        assert len(masks) <= 1, f"unexpected scanmask count for {name}: {masks}"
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
                if name in POINTER_KERNELS:
                    rs.POINTER_KERNELS.add(name)
                rs.CALL_GUARDS[name] = {"pa_raise"} if name in POINTER_KERNELS else set()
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
                    code = rs.run("objdump", "-d", exe)
                    need = {(f"kernel_{k}", pub) for k, (_, _, pubs) in KERNELS.items() for pub, _ in pubs}
                    # Buffer wrappers are verified directly in probe_obj below.
                    need = {pair for pair in need if not pair[1].startswith("pa_buffer_")}
                    origin = ""
                    for ln in code.splitlines():
                        if ln.endswith(">:"):
                            origin = ln.partition("<")[2][:-2]
                        elif "call" in ln:
                            m = re.search(r"\bcallq?\s+[0-9a-f]+ <(\w+)>", ln)
                            if m:
                                need.discard((m[1], origin))
                    assert not need, f"missing wrapper->kernel calls: {need}"

        # Also check buffer wrapper -> kernel bindings inside linked probe_exe.
        pcode = rs.run("objdump", "-d", probe_exe)
        buf_need = {(f"kernel_{k}", pub) for k, (_, _, pubs) in KERNELS.items()
                    for pub, _ in pubs if pub.startswith("pa_buffer_")}
        origin = ""
        for ln in pcode.splitlines():
            if ln.endswith(">:"):
                origin = ln.partition("<")[2][:-2]
            elif "call" in ln:
                m = re.search(r"\bcallq?\s+[0-9a-f]+ <(\w+)>", ln)
                if m:
                    buf_need.discard((m[1], origin))
        assert not buf_need, f"missing buffer wrapper->kernel calls: {buf_need}"

        # Differential check for exact ZeroDivisionError message parity with reference.
        diff_src = work / "diff_cplx.py"
        diff_src.write_text(
            'try:\n    print(str(complex(1.0, 0.0) / complex(0.0, 0.0)))\n'
            'except ZeroDivisionError as e:\n    print(str(e))\n',
            encoding="ascii",
        )
        diff_outs = []
        for label, rt in (("reference", rs.REFERENCE), ("candidate", cand)):
            exe = work / f"diff-{label}"
            rs.run(rs.COMPILER, "build", "-O2", "-o", exe, diff_src, runtime=rt)
            diff_outs.append(rs.run(exe))
        assert diff_outs[0] == diff_outs[1], diff_outs

        print(f"PASS {MODULE}: probe_cases={probe_cases} oracle_lines={len(want.splitlines())} "
              f"bridge_imports={bridge_imports}")


if __name__ == "__main__":
    build_and_verify()
