"""Standalone verification for P2-03 fmt_repr runtime pilot package."""
import ast
from pathlib import Path
import re
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bootstrap"))
import runtime_selfhost as rs  # noqa: E402
import runtime_signatures as signatures  # noqa: E402

MODULE = "fmt_repr"
SOURCE = ROOT / "runtime/selfhost/fmt_repr.py"
BRIDGE = ROOT / "bootstrap/runtime_selfhost_fmt_repr.c"
ORACLE = ROOT / "bootstrap/runtime_selfhost_fmt_repr.py"

KERNELS = {
    "rt_repr_str": ("i", "piwi", (("pa_repr_str", "pp"),)),
    "rt_fmt_parse_spec": ("i", "piioi", (("pa_fmt_i64", "pip"), ("pa_fmt_u64", "pip"), ("pa_fmt_bool", "pip"))),
    "rt_fmt_uint_group": ("i", "uiiiwi", (("pa_fmt_i64", "pip"), ("pa_fmt_u64", "pip"))),
    "rt_fmt_pad_write": ("i", "pipqwi", (("pa_fmt_i64", "pip"), ("pa_fmt_u64", "pip"), ("pa_fmt_bool", "pip"))),
}
FALLBACKS = ("pa_repr_str", "pa_fmt_i64", "pa_fmt_u64", "pa_fmt_bool")
POINTER_KERNELS = set(KERNELS)
EXTRA_GUARDS = {
    "rt_fmt_uint_group": {"pa_panic_div0", "pa_panic_overflow"},
    "rt_fmt_pad_write": {"pa_panic_div0", "pa_panic_overflow"},
}

PROBE_C = r"""
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>

typedef const uint8_t* Bytes;
extern int64_t kernel_rt_repr_str(Bytes, int64_t, uint8_t*, int64_t);
extern int64_t kernel_rt_fmt_parse_spec(Bytes, int64_t, int64_t, int64_t*, int64_t);
extern int64_t kernel_rt_fmt_uint_group(uint64_t, int64_t, int64_t, int64_t, uint8_t*, int64_t);
extern int64_t kernel_rt_fmt_pad_write(Bytes, int64_t, Bytes, const int64_t*, uint8_t*, int64_t);

int main(void) {
    long page = sysconf(_SC_PAGESIZE);
    if (page <= 0) return 1;
    uint8_t* mem = mmap(NULL, 5 * page, PROT_NONE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (mem == MAP_FAILED) return 1;
    uint8_t* input = mem + page;
    uint8_t* output = mem + 3 * page;
    if (mprotect(input, page, PROT_READ | PROT_WRITE) ||
        mprotect(output, page, PROT_READ | PROT_WRITE)) return 2;

    long cases = 0;
    /* repr_str guard page, C1, U+2028/U+2029, quote selection, short capacity. */
    static const uint8_t raw[] = "a'b\n\t\r\x00\x7f\xc2\x85\xe2\x80\xa8\xe2\x80\xa9";
    static const char want[] = "\"a'b\\n\\t\\r\\x00\\x7f\\x85\\u2028\\u2029\"";
    int64_t rn = (int64_t)sizeof(raw) - 1;
    int64_t wn = (int64_t)strlen(want);
    memcpy(input + page - rn, raw, (size_t)rn);
    if (mprotect(input, page, PROT_READ)) return 2;
    Bytes src = input + page - rn;
    uint8_t* dst = output + page - wn;
    if (kernel_rt_repr_str(src, rn, NULL, -1) != wn) return 3;
    if (kernel_rt_repr_str(src, rn, dst, wn) != wn) return 4;
    if (memcmp(dst, want, (size_t)wn)) return 5;
    if (kernel_rt_repr_str(src, rn, dst, wn - 1) != -1) return 6;
    ++cases;

    /* parse_spec guard page, UTF-8 fill, zero flag, grouping, overflow, invalid. */
    static const uint8_t spec1[] = "\xc2\xb7^+012,d";
    int64_t sn = (int64_t)sizeof(spec1) - 1;
    if (mprotect(input, page, PROT_READ | PROT_WRITE)) return 7;
    memcpy(input + page - sn, spec1, (size_t)sn);
    if (mprotect(input, page, PROT_READ)) return 7;
    int64_t f[9];
    if (kernel_rt_fmt_parse_spec(input + page - sn, sn, 0, f, 8) != -1) return 8;
    if (kernel_rt_fmt_parse_spec(input + page - sn, sn, 0, f, 9) != 0) return 9;
    if (f[0] != 0 || f[1] != '0' || f[2] != '^' || f[3] != '+' ||
        f[4] != 0 || f[5] != 12 || f[6] != ',' || f[7] != -1 || f[8] != 'd') return 10;
    static const uint8_t spec2[] = "\xc2\xb7<10s";
    if (kernel_rt_fmt_parse_spec(spec2, (int64_t)sizeof(spec2) - 1, 0, f, 9) != 0) return 11;
    if (f[0] != 2 || f[2] != '<' || f[5] != 10 || f[8] != 's') return 12;
    if (kernel_rt_fmt_parse_spec((Bytes)"bad!", 4, 0, f, 9) != -2) return 13;
    if (kernel_rt_fmt_parse_spec((Bytes)"99999999999d", 12, 0, f, 9) != -3) return 14;
    ++cases;

    /* uint_group measure, guard page, short capacity, bases 2/8/10/16. */
    struct { uint64_t v; int64_t base, up, gc; const char* want; } ug[] = {
        {0, 10, 0, 0, "0"},
        {1234567, 10, 0, ',', "1,234,567"},
        {1234567, 10, 0, '_', "1_234_567"},
        {0xdeadbeefULL, 16, 1, '_', "DEAD_BEEF"},
        {0xff, 2, 0, '_', "1111_1111"},
        {077777, 8, 0, '_', "7_7777"},
        {UINT64_MAX, 10, 0, ',', "18,446,744,073,709,551,615"},
    };
    for (size_t i = 0; i < sizeof(ug) / sizeof(ug[0]); ++i) {
        int64_t len = (int64_t)strlen(ug[i].want);
        uint8_t* d = output + page - len;
        if (kernel_rt_fmt_uint_group(ug[i].v, ug[i].base, ug[i].up, ug[i].gc, NULL, -1) != len)
            return 20 + (int)i;
        if (kernel_rt_fmt_uint_group(ug[i].v, ug[i].base, ug[i].up, ug[i].gc, d, len) != len)
            return 30 + (int)i;
        if (memcmp(d, ug[i].want, (size_t)len)) return 40 + (int)i;
        if (kernel_rt_fmt_uint_group(ug[i].v, ug[i].base, ug[i].up, ug[i].gc, d, len - 1) != -1)
            return 50 + (int)i;
        ++cases;
    }

    /* pad_write measure, guard page, short capacity, = alignment with 0x prefix. */
    int64_t meta[6] = {'-', 3, 1, '=', 10, 2};
    uint8_t* pd = output + page - 10;
    if (kernel_rt_fmt_pad_write((Bytes)"ff", 2, (Bytes)"0", meta, NULL, -1) != 10) return 60;
    if (kernel_rt_fmt_pad_write((Bytes)"ff", 2, (Bytes)"0", meta, pd, 10) != 10) return 61;
    if (memcmp(pd, "-0x00000ff", 10)) return 62;
    if (kernel_rt_fmt_pad_write((Bytes)"ff", 2, (Bytes)"0", meta, pd, 9) != -1) return 63;
    int64_t meta_utf8[6] = {0, 0, 2, '^', 7, 2};
    uint8_t* pd2 = output + page - 12;
    if (kernel_rt_fmt_pad_write((Bytes)"42", 2, (Bytes)"\xc2\xb7", meta_utf8, NULL, -1) != 12) return 64;
    if (kernel_rt_fmt_pad_write((Bytes)"42", 2, (Bytes)"\xc2\xb7", meta_utf8, pd2, 12) != 12) return 65;
    if (memcmp(pd2, "\xc2\xb7\xc2\xb7" "42" "\xc2\xb7\xc2\xb7\xc2\xb7", 12)) return 66;
    if (kernel_rt_fmt_pad_write((Bytes)"42", 2, (Bytes)"\xc2\xb7", meta_utf8, pd2, 11) != -1) return 67;
    ++cases;

    printf("%ld\n", cases);
    return 0;
}
"""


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
             "q": "ptr[int]", "o": "ptr[int]", "m": "ptr[int]", "g": "ptr[float]"}
    for f in funcs:
        res, params, _ = KERNELS[f.name]
        assert isinstance(f, ast.FunctionDef) and not f.decorator_list
        assert ast.unparse(f.returns) == types[res]
        assert not any(isinstance(n, ast.Call) for n in ast.walk(f))
        assert [ast.unparse(a.annotation) for a in f.args.args] == [types[c] for c in params]
        if any(c in params for c in "pqwomgs"):
            rs.check_borrowed_bytes(f, params)


def extract_leaf(text, symbol, name):
    # Support pointer kernels that emit zero scan masks when no pointer spills.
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
    literals = section + text[len(section):].partition(section)[0]
    masks = re.findall(r"([.]Lscanmask[0-9]+)\(%rip\)", body)
    assert len(masks) <= 1, f"unexpected scanmask count for {name}: {masks}"
    data = literals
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
                rs.CALL_GUARDS[name] = (
                    ({"pa_raise"} if name in POINTER_KERNELS else set())
                    | EXTRA_GUARDS.get(name, set())
                )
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
                    need = {
                        ("kernel_rt_repr_str", "pa_repr_str"),
                        ("kernel_rt_fmt_parse_spec", "pa_fmt_i64"),
                        ("kernel_rt_fmt_parse_spec", "pa_fmt_u64"),
                        ("kernel_rt_fmt_parse_spec", "pa_fmt_bool"),
                        ("kernel_rt_fmt_uint_group", "fmt_int_core"),
                        ("kernel_rt_fmt_pad_write", "fmt_pad_with"),
                        ("fmt_int_core", "pa_fmt_i64"),
                        ("fmt_int_core", "pa_fmt_u64"),
                        ("fmt_pad_with", "fmt_int_core"),
                        ("fmt_pad_with", "pa_fmt_bool"),
                    }
                    origin = ""
                    for ln in code.splitlines():
                        if ln.endswith(">:"):
                            origin = ln.partition("<")[2][:-2]
                        elif "call" in ln:
                            m = re.search(r"\bcallq?\s+[0-9a-f]+ <(\w+)>", ln)
                            if m:
                                need.discard((m[1], origin))
                    assert not need, f"missing wrapper->kernel calls: {need}"

        # Differential check for specs and messages where rt_format.c differs from CPython.
        diff_src = work / "diff_fmt.py"
        diff_src.write_text(
            'def fi(v: int, sp: str) -> str:\n    return format(v, sp)\n'
            'def fb(v: bool, sp: str) -> str:\n    return format(v, sp)\n'
            'vals: list[int] = [0, -42, 1234567]\n'
            'for v in vals:\n'
            '    print(fi(v, "016_x"), fi(v, "016,d"))\n'
            'bsp: list[str] = ["s", "<8", ">8", "^8", "*^9"]\n'
            'for sp in bsp:\n'
            '    print(fb(True, sp), fb(False, sp))\n'
            'bad: list[str] = ["z", "10.2d", ",x", "bad!"]\n'
            'for sp in bad:\n'
            '    try:\n        print(fi(42, sp))\n'
            '    except ValueError as e:\n        print(str(e))\n'
            'try:\n    print(fb(True, "z"))\n'
            'except ValueError as e:\n    print(str(e))\n',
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
