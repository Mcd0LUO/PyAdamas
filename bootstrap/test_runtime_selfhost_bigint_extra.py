"""Standalone verification for bigint_extra runtime pilot package."""
import ast
from pathlib import Path
import re
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bootstrap"))
import runtime_selfhost as rs  # noqa: E402
import runtime_signatures as signatures  # noqa: E402

MODULE = "bigint_extra"
SOURCE = ROOT / "runtime/selfhost/bigint_extra.py"
BRIDGE = ROOT / "bootstrap/runtime_selfhost_bigint_extra.c"
ORACLE = ROOT / "bootstrap/runtime_selfhost_bigint_extra.py"

KERNELS = {
    "rt_mag_lshift_bits": ("i", "xzii", (
        ("pa_big_truediv", "fpp"),
        ("pa_big_cmp_f64", "ipf"),
    )),
    "rt_mag_rshift_bits": ("i", "xzii", (("pa_big_truediv", "fpp"),)),
    "rt_mag_knuth_step": ("u", "xzii", (("pa_big_truediv", "fpp"),)),
    "rt_big_top64_sticky": ("u", "zii", (("pa_big_to_f64", "fp"),)),
    "rt_big_low_nonzero": ("i", "zii", (
        ("pa_big_exact_f64", "ipp"),
        ("pa_big_truediv", "fpp"),
    )),
    "rt_big_parse_scan": ("i", "piioi", (
        ("pa_big_from_str", "ppi"),
        ("pa_big_from_cstr", "ppi"),
    )),
    "rt_big_muladd1": ("i", "xiiuu", (
        ("pa_big_from_str", "ppi"),
        ("pa_big_from_cstr", "ppi"),
    )),
}
FALLBACKS = (
    "pa_big_truediv",
    "pa_big_to_f64",
    "pa_big_exact_f64",
    "pa_big_cmp_f64",
    "pa_big_from_str",
    "pa_big_from_cstr",
)
UNCATALOGED = {
    "pa_big_exact_f64": "ipp",
    "pa_big_from_cstr": "ppi",
}
EXTRA_GUARDS = {
    "rt_mag_knuth_step": {"pa_panic_div0", "pa_panic_overflow"},
}

PROBE_C = r"""
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>

extern int64_t kernel_rt_mag_lshift_bits(uint32_t*, const uint32_t*, int64_t, int64_t);
extern int64_t kernel_rt_mag_rshift_bits(uint32_t*, const uint32_t*, int64_t, int64_t);
extern uint64_t kernel_rt_mag_knuth_step(uint32_t*, const uint32_t*, int64_t, int64_t);
extern uint64_t kernel_rt_big_top64_sticky(const uint32_t*, int64_t, int64_t);
extern int64_t kernel_rt_big_low_nonzero(const uint32_t*, int64_t, int64_t);
extern int64_t kernel_rt_big_parse_scan(const uint8_t*, int64_t, int64_t, int64_t*, int64_t);
extern int64_t kernel_rt_big_muladd1(uint32_t*, int64_t, int64_t, uint64_t, uint64_t);
extern int pa_big_exact_f64(void*, double*);
extern void* pa_big_from_cstr(const char*, int64_t);
extern void* pa_big_from_str(void*, int64_t);
extern void* pa_big_str(void*);
extern double pa_big_truediv(void*, void*);

int main(void) {
    long page = sysconf(_SC_PAGESIZE);
    if (page <= 0) return 1;
    uint8_t* mem = mmap(NULL, 9 * page, PROT_NONE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (mem == MAP_FAILED) return 1;
    uint8_t* ro = mem + page;
    uint8_t* rw = mem + 3 * page;
    uint8_t* tx = mem + 5 * page;
    uint8_t* ow = mem + 7 * page;
    if (mprotect(ro, page, PROT_READ | PROT_WRITE) ||
        mprotect(rw, page, PROT_READ | PROT_WRITE) ||
        mprotect(tx, page, PROT_READ | PROT_WRITE) ||
        mprotect(ow, page, PROT_READ | PROT_WRITE)) return 2;

    uint32_t raw_a[4] = {0x00000001u, 0x00000000u, 0x89abcdefu, 0x01234567u};
    uint32_t* a = (uint32_t*)(ro + page - sizeof(raw_a));
    memcpy(a, raw_a, sizeof(raw_a));
    if (mprotect(ro, page, PROT_READ)) return 2;

    long cases = 0;
    uint32_t* lo = (uint32_t*)(rw + page - 4 * 4);
    int64_t carry = kernel_rt_mag_lshift_bits(lo, a, 4, 4);
    if (carry != 0 || lo[0] != 0x10u || lo[1] != 0u ||
        lo[2] != 0x9abcdef0u || lo[3] != 0x12345678u) return 3;
    uint32_t* sh = (uint32_t*)(rw + page - 4 * 4);
    int64_t c2 = kernel_rt_mag_lshift_bits(sh, a, 4, 8);
    if (c2 != 0x01 || sh[3] != 0x23456789u) return 4;
    cases += 2;

    /* Knuth step on normalized 2-limb divisor and 4-limb dividend. */
    uint32_t vraw[2] = {0xffffffffu, 0x80000000u};
    uint32_t* ubuf = (uint32_t*)(rw + page - 5 * 4);
    ubuf[0] = 0x11111111u;
    ubuf[1] = 0x22222222u;
    ubuf[2] = 0x33333333u;
    ubuf[3] = 0x7fffffffu;
    ubuf[4] = 0x80000000u; /* force qhat > 0xFFFFFFFF adjustment path */
    uint64_t qhat = kernel_rt_mag_knuth_step(ubuf, vraw, 2, 2);
    if (qhat != 0xffffffffull) return 5;
    /* Classic 3-limb Knuth D add-back case (qhat overestimates by 1). */
    uint32_t v3[3] = {0xffffffffu, 0x00000000u, 0x80000000u};
    uint32_t u4[4] = {0x00000000u, 0x00000000u, 0x00000000u, 0x7fffffffu};
    if (kernel_rt_mag_knuth_step(u4, v3, 3, 0) != 0xfffffffdu) return 5;
    if (u4[0] != 0xfffffffdu || u4[1] != 0x00000003u || u4[2] != 0x7fffffffu || u4[3] != 0) return 5;
    cases += 2;

    uint32_t uraw[3] = {0x9abcdef0u, 0x12345678u, 0x00000005u};
    uint32_t* ro_out = (uint32_t*)(rw + page - 2 * 4);
    if (kernel_rt_mag_rshift_bits(ro_out, uraw, 2, 4) != 2) return 6;
    if (ro_out[0] != 0x89abcdefu || ro_out[1] != 0x51234567u) return 7;
    cases += 2;

    uint64_t top = kernel_rt_big_top64_sticky(a, 4, 60);
    uint64_t want_top = 0x123456789abcdef1ull; /* bit 0 set by sticky a[0]=1 */
    if (top != want_top) return 8;
    if (kernel_rt_big_low_nonzero(a, 4, 0) != 0) return 9;
    if (kernel_rt_big_low_nonzero(a, 4, 1) != 1) return 10;
    if (kernel_rt_big_low_nonzero(a, 4, 65) != 1) return 11;
    uint32_t zraw[2] = {0u, 0x80000000u};
    if (kernel_rt_big_low_nonzero(zraw, 2, 63) != 0) return 12;
    if (kernel_rt_big_low_nonzero(zraw, 2, 64) != 1) return 13;
    cases += 6;

    const char* s = "  -0x_1a_2b  ";
    int64_t slen = (int64_t)strlen(s);
    uint8_t* sp = tx + page - slen;
    memcpy(sp, s, (size_t)slen);
    if (mprotect(tx, page, PROT_READ)) return 2;
    int64_t* info = (int64_t*)(ow + page - 4 * 8);
    if (kernel_rt_big_parse_scan(sp, slen, 0, info, 4) != 1) return 14;
    if (info[0] != 6 || info[1] != 11 || info[2] != -1 || info[3] != 16) return 15;
    if (kernel_rt_big_parse_scan(sp, slen, 10, info, 4) != 0) return 16;
    if (kernel_rt_big_parse_scan(sp, slen, 0, info, 3) != 0) return 17;
    cases += 4;

    uint32_t* acc = (uint32_t*)(rw + page - 2 * 4);
    acc[0] = 0xffffffffu;
    acc[1] = 0;
    int64_t an = kernel_rt_big_muladd1(acc, 1, 2, 16, 15);
    if (an != 2 || acc[0] != 0xffffffffu || acc[1] != 15u) return 18;
    if (kernel_rt_big_muladd1(acc, 2, 2, 0x20000000ull, 0) != -1) return 19;
    cases += 2;

    /* Direct C wrapper checks for uncataloged functions and multi-limb truediv. */
    void* exact = pa_big_from_cstr("9007199254740992", 10);
    void* inexact = pa_big_from_cstr("9007199254740993", 10);
    double out = 0.0;
    if (!pa_big_exact_f64(exact, &out) || out != 9007199254740992.0) return 20;
    if (pa_big_exact_f64(inexact, &out)) return 21;
    void* den = pa_big_from_cstr("0x100000000000000000000", 0);
    void* num = pa_big_from_cstr("0x380000000000000000000", 0);
    if (pa_big_truediv(num, den) != 3.5) return 22;
    void* oct = pa_big_from_cstr("  +0o_76543210_76543210  ", 0);
    void* bin = pa_big_from_cstr("0b_1111_1010_1100_0110_1000_1000_1111_1010_1100_0110_1000_1000", 0);
    void* z36 = pa_big_from_cstr("  zzyyxxyy_11223344  ", 36);
    void* z0 = pa_big_from_cstr("00_0000", 0);
    if (pa_big_truediv(oct, bin) != 1.0) return 23;
    if (pa_big_truediv(z0, z36) != 0.0) return 24;
    void* oct_s = pa_big_str(oct);
    void* oct2 = pa_big_from_str(oct_s, 10);
    if (pa_big_truediv(oct, oct2) != 1.0) return 25;
    cases += 8;

    printf("%ld\n", cases);
    return 0;
}
"""


def check_borrowed(f, params):
    if "o" in params and (params.count("o") != 1 or not params.endswith("oi")):
        raise ValueError("expected one word output pointer followed by capacity")
    if "x" in params and params.count("x") != 1:
        raise ValueError("expected one read-write u32 pointer")
    stores = {node.targets[0] for node in ast.walk(f)
              if isinstance(node, ast.Assign) and len(node.targets) == 1}
    pointers = {a.arg: t for a, t in zip(f.args.args, params) if t in "pqwoxz"}
    for node in ast.walk(f):
        if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name):
            mode = pointers.get(node.value.id)
            if mode == "o":
                assert node in stores and not isinstance(node.slice, ast.Slice)
            elif mode == "x":
                assert not isinstance(node.slice, ast.Slice) and isinstance(node.ctx, (ast.Load, ast.Store))
            else:
                assert isinstance(node.ctx, ast.Load)
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.Name) and child.id in pointers:
                assert isinstance(node, ast.Subscript) and node.value is child


def check_contract():
    rows = {}
    seen = {}
    for _, (_, _, publics) in KERNELS.items():
        for public, sig in publics:
            expected = UNCATALOGED.get(public)
            if expected is None:
                expected = rs.runtime_entry(public).signature
            assert expected == sig, (public, sig, expected)
            if public in seen:
                assert seen[public] == sig
                continue
            seen[public] = sig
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
        if any(c in params for c in "pqwoxz"):
            check_borrowed(f, params)


def extract_leaf(text, symbol, name):
    begin = f"\t.type {symbol}, @function\n"
    end = f"\t.size {symbol}, .-{symbol}\n"
    assert text.count(begin) == 1 and text.count(end) == 1
    body, sep, _ = text.partition(begin)[2].partition(end)
    assert sep and body.startswith(symbol + ":\n") and "\t.type " not in body
    allowed_calls = {"pa_recursion_guard", "pa_raise"} | EXTRA_GUARDS.get(name, set())
    for call in re.findall(r"^\s*callq?\s+([^\s]+)", body, re.MULTILINE):
        assert call in allowed_calls, f"not a leaf: {symbol} calls {call}"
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
                rs.CALL_GUARDS[name] = {"pa_raise"} | EXTRA_GUARDS.get(name, set())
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
            ("kernel_rt_mag_lshift_bits", "pa_big_truediv"),
            ("kernel_rt_mag_rshift_bits", "pa_big_truediv"),
            ("kernel_rt_mag_knuth_step", "pa_big_truediv"),
            ("kernel_rt_mag_lshift_bits", "pa_big_cmp_f64"),
            ("kernel_rt_big_top64_sticky", "pa_big_to_f64"),
            ("kernel_rt_big_low_nonzero", "pa_big_exact_f64"),
            ("kernel_rt_big_low_nonzero", "pa_big_truediv"),
            ("kernel_rt_big_parse_scan", "pa_big_from_str"),
            ("kernel_rt_big_muladd1", "pa_big_from_str"),
            ("kernel_rt_big_parse_scan", "pa_big_from_cstr"),
            ("kernel_rt_big_muladd1", "pa_big_from_cstr"),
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
