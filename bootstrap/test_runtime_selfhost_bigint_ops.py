"""Standalone verification for bigint_ops runtime pilot package."""
import ast
from pathlib import Path
import re
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bootstrap"))
import runtime_selfhost as rs  # noqa: E402
import runtime_signatures as signatures  # noqa: E402

MODULE = "bigint_ops"
SOURCE = ROOT / "runtime/selfhost/bigint_ops.py"
BRIDGE = ROOT / "bootstrap/runtime_selfhost_bigint_ops.c"
ORACLE = ROOT / "bootstrap/runtime_selfhost_bigint_ops.py"

KERNELS = {
    "rt_big_bitlen": ("i", "zi", (
        ("pa_big_lshift", "ppp"),
        ("pa_big_rshift", "ppp"),
        ("pa_big_to_base", "ppi"),
    )),
    "rt_mag_div1": ("u", "xziu", (
        ("pa_big_floordiv", "ppp"),
        ("pa_big_mod", "ppp"),
        ("pa_big_str", "pp"),
    )),
    "rt_mag_bitop": ("i", "xziiziii", (
        ("pa_big_and", "ppp"),
        ("pa_big_or", "ppp"),
        ("pa_big_xor", "ppp"),
    )),
    "rt_mag_lshift": ("i", "xziii", (("pa_big_lshift", "ppp"),)),
    "rt_mag_rshift": ("i", "xziii", (("pa_big_rshift", "ppp"),)),
    "rt_big_to_base_digits": ("i", "ziiiwi", (("pa_big_to_base", "ppi"),)),
}
FALLBACKS = (
    "pa_big_floordiv",
    "pa_big_mod",
    "pa_big_and",
    "pa_big_or",
    "pa_big_xor",
    "pa_big_lshift",
    "pa_big_rshift",
    "pa_big_str",
    "pa_big_to_base",
)
POINTER_KERNELS = set(KERNELS)
EXTRA_GUARDS = {
    "rt_mag_div1": {"pa_panic_div0", "pa_panic_overflow"},
}

PROBE_C = r"""
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>

extern int64_t kernel_rt_big_bitlen(const uint32_t*, int64_t);
extern uint64_t kernel_rt_mag_div1(uint32_t*, const uint32_t*, int64_t, uint64_t);
extern int64_t kernel_rt_mag_bitop(uint32_t*, const uint32_t*, int64_t, int64_t,
                                   const uint32_t*, int64_t, int64_t, int64_t);
extern int64_t kernel_rt_mag_lshift(uint32_t*, const uint32_t*, int64_t, int64_t, int64_t);
extern int64_t kernel_rt_mag_rshift(uint32_t*, const uint32_t*, int64_t, int64_t, int64_t);
extern int64_t kernel_rt_big_to_base_digits(const uint32_t*, int64_t, int64_t, int64_t,
                                            uint8_t*, int64_t);

int main(void) {
    long page = sysconf(_SC_PAGESIZE);
    if (page <= 0) return 1;
    uint8_t* mem = mmap(NULL, 7 * page, PROT_NONE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (mem == MAP_FAILED) return 1;
    uint8_t* ro = mem + page;
    uint8_t* rw = mem + 3 * page;
    uint8_t* ch = mem + 5 * page;
    if (mprotect(ro, page, PROT_READ | PROT_WRITE) ||
        mprotect(rw, page, PROT_READ | PROT_WRITE) ||
        mprotect(ch, page, PROT_READ | PROT_WRITE)) return 2;

    uint32_t raw_a[3] = {0xffffffffu, 0xfffffffeu, 0x00000005u};
    uint32_t raw_b[2] = {0x00000003u, 0x00000001u};
    uint32_t* a = (uint32_t*)(ro + page - sizeof(raw_a));
    uint32_t* b = a - 2;
    memcpy(a, raw_a, sizeof(raw_a));
    memcpy(b, raw_b, sizeof(raw_b));
    if (mprotect(ro, page, PROT_READ)) return 2;

    long cases = 0;
    if (kernel_rt_big_bitlen(a, 0) != 0) return 3;
    if (kernel_rt_big_bitlen(a, 3) != 67) return 4;
    cases += 2;

    uint32_t* q = (uint32_t*)(rw + page - 3 * 4);
    uint64_t rem = kernel_rt_mag_div1(q, a, 3, 0xffffffffull);
    uint64_t ref_rem = 0;
    uint32_t ref_q[3];
    for (int i = 2; i >= 0; --i) {
        uint64_t cur = (ref_rem << 32) | raw_a[i];
        ref_q[i] = (uint32_t)(cur / 0xffffffffull);
        ref_rem = cur % 0xffffffffull;
    }
    if (rem != ref_rem || memcmp(q, ref_q, sizeof(ref_q))) return 5;
    if (kernel_rt_mag_div1(q, a, 3, 0) != 0) return 6;
    cases += 2;

    /* (-a) & b in infinite two's complement; verify against exact reference limbs. */
    uint32_t* bout = (uint32_t*)(rw + page - 4 * 4);
    int64_t blen = kernel_rt_mag_bitop(bout, a, 3, 1, b, 2, 0, 0);
    if (blen != 2 || bout[0] != 1u || bout[1] != 1u) return 7;
    cases += 1;

    /* Shift left by 1 limb + 5 bits across guard-page tail. */
    uint32_t* lout = (uint32_t*)(rw + page - 5 * 4);
    memset(lout, 0, 5 * 4);
    int64_t lres = kernel_rt_mag_lshift(lout, a, 3, 1, 5);
    if (lres != 4 || lout[0] != 0 || lout[1] != 0xffffffe0u ||
        lout[2] != 0xffffffdfu || lout[3] != 0x000000bfu) return 8;
    cases += 1;

    /* Shift right by 1 limb + 4 bits with sticky bit set. */
    uint32_t* rout = (uint32_t*)(rw + page - 2 * 4);
    int64_t rinfo = kernel_rt_mag_rshift(rout, a, 3, 1, 4);
    if (rinfo != ((1 << 1) | 1) || rout[0] != 0x5fffffffu || rout[1] != 0) return 9;
    cases += 1;

    /* Base-16 and base-8 digits ending at guard page; short capacity returns -1. */
    uint8_t* d17 = ch + page - 17;
    if (kernel_rt_big_to_base_digits(a, 3, 4, 17, d17, 17) != 17) return 10;
    if (memcmp(d17, "5fffffffeffffffff", 17)) return 11;
    if (kernel_rt_big_to_base_digits(a, 3, 4, 17, d17, 16) != -1) return 12;
    if (kernel_rt_big_to_base_digits(a, 3, 5, 17, d17, 17) != -1) return 13;
    cases += 3;

    printf("%ld\n", cases);
    return 0;
}
"""


def check_borrowed(f, params):
    stores = {node.targets[0] for node in ast.walk(f)
              if isinstance(node, ast.Assign) and len(node.targets) == 1}
    pointers = {a.arg: t for a, t in zip(f.args.args, params) if t in "pqwomgxrz"}
    for node in ast.walk(f):
        if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name):
            mode = pointers.get(node.value.id)
            if mode == "w":
                assert node in stores and not isinstance(node.slice, ast.Slice)
            elif mode in ("m", "x", "r"):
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
            assert rs.runtime_entry(public).signature == sig, (public, sig)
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
        if any(c in params for c in "pqwomgxrz"):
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

        # Compile Knuth D leaf helpers from bigint_extra.py for standalone nb > 1 verification.
        ex_src = ROOT / "runtime/selfhost/bigint_extra.py"
        ex_asm = work / "bigint_extra.s"
        ex_obj = work / "bigint_extra.o"
        rs.run(rs.COMPILER, "asm", "-O2", ex_src.relative_to(ROOT), "-o", ex_asm)
        rs.run("cc", "-c", ex_asm, "-o", ex_obj)
        ex_rows = rs.symbols(ex_obj, "--defined-only")
        ex_text = ex_asm.read_text()
        knuth_names = {
            "rt_mag_lshift_bits": set(),
            "rt_mag_rshift_bits": set(),
            "rt_mag_knuth_step": {"pa_panic_div0", "pa_panic_overflow"},
        }
        knuth_leaves = []
        for kname, kguards in knuth_names.items():
            ksym = rs.select_function(ex_rows, kname)
            kleaf = work / f"{kname}.o"
            old_g = EXTRA_GUARDS.get(kname)
            EXTRA_GUARDS[kname] = kguards
            try:
                rs.run("cc", "-c", "-x", "assembler", "-", "-o", kleaf,
                       data=extract_leaf(ex_text, ksym, kname))
            finally:
                if old_g is None:
                    EXTRA_GUARDS.pop(kname, None)
                else:
                    EXTRA_GUARDS[kname] = old_g
            ktarget = f"kernel_{kname}"
            rs.run("objcopy", f"--redefine-sym={ksym}={ktarget}", "--globalize-symbol", ktarget, kleaf)
            knuth_leaves.append(kleaf)
        shim_src = work / "shim.c"
        shim_obj = work / "shim.o"
        shim_src.write_text(
            '#include <stdint.h>\n#include <stdlib.h>\n#include <string.h>\n'
            'extern int64_t kernel_rt_mag_lshift_bits(uint32_t*, const uint32_t*, int64_t, int64_t);\n'
            'extern int64_t kernel_rt_mag_rshift_bits(uint32_t*, const uint32_t*, int64_t, int64_t);\n'
            'extern uint64_t kernel_rt_mag_knuth_step(uint32_t*, const uint32_t*, int64_t, int64_t);\n'
            'void pilot_big_divmod_multi(const uint32_t* a, int64_t na, const uint32_t* b, int64_t nb,\n'
            '                            uint32_t* q, uint32_t* r) {\n'
            '    if (na != nb ? na < nb : 0) { if (na > 0) memcpy(r, a, (size_t)na * 4); return; }\n'
            '    if (na == nb) {\n'
            '        for (int64_t i = na; i-- > 0;) if (a[i] != b[i]) {\n'
            '            if (a[i] < b[i]) { memcpy(r, a, (size_t)na * 4); return; }\n'
            '            break;\n'
            '        }\n'
            '    }\n'
            '    int64_t s = 0; uint32_t top = b[nb - 1];\n'
            '    while ((top & 0x80000000u) == 0) { top <<= 1; ++s; }\n'
            '    uint32_t* u = (uint32_t*)calloc((size_t)(na + 1), 4);\n'
            '    uint32_t* v = (uint32_t*)calloc((size_t)nb, 4);\n'
            '    u[na] = (uint32_t)kernel_rt_mag_lshift_bits(u, a, na, s);\n'
            '    (void)kernel_rt_mag_lshift_bits(v, b, nb, s);\n'
            '    for (int64_t j = na - nb; j >= 0; --j)\n'
            '        q[j] = (uint32_t)kernel_rt_mag_knuth_step(u, v, nb, j);\n'
            '    (void)kernel_rt_mag_rshift_bits(r, u, nb, s);\n'
            '    free(u); free(v);\n'
            '}\n',
            encoding="ascii")
        rs.run("cc", "-std=gnu11", "-O2", "-c", shim_src, "-o", shim_obj)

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
        rs.run("ld", "-r", "-o", cand, base, bridge, shim_obj, *leaves, *knuth_leaves)
        priv = ([f"kernel_{n}" for n in KERNELS] + [f"kernel_{n}" for n in knuth_names]
                + ["pilot_big_divmod_multi"] + list(aliases.values()) + [f"original_{p}" for p in FALLBACKS])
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
            ("kernel_rt_mag_div1", "pa_big_floordiv"),
            ("kernel_rt_mag_div1", "pa_big_mod"),
            ("kernel_rt_mag_div1", "pa_big_str"),
            ("kernel_rt_mag_bitop", "pa_big_and"),
            ("kernel_rt_mag_bitop", "pa_big_or"),
            ("kernel_rt_mag_bitop", "pa_big_xor"),
            ("kernel_rt_mag_lshift", "pa_big_lshift"),
            ("kernel_rt_mag_rshift", "pa_big_rshift"),
            ("kernel_rt_big_bitlen", "pa_big_to_base"),
            ("kernel_rt_big_to_base_digits", "pa_big_to_base"),
            ("pilot_big_divmod_multi", "pa_big_floordiv"),
            ("pilot_big_divmod_multi", "pa_big_mod"),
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
