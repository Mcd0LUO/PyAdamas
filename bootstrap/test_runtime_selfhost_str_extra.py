"""Standalone verification for P1-1b str_extra runtime pilot package."""
import ast
from pathlib import Path
import re
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bootstrap"))
import runtime_selfhost as rs  # noqa: E402
import runtime_signatures as signatures  # noqa: E402

MODULE = "str_extra"
SOURCE = ROOT / "runtime/selfhost/str_extra.py"
BRIDGE = ROOT / "bootstrap/runtime_selfhost_str_extra.c"
ORACLE = ROOT / "bootstrap/runtime_selfhost_str_extra.py"

KERNELS = {
    "rt_zfill": ("i", "piiiwi", (("pa_str_method", "ipiiii"),)),
    "rt_justify": ("i", "piipiiiwi", (("pa_str_method", "ipiiii"),)),
    "rt_affix_eq": ("i", "pipii", (("pa_str_method", "ipiiii"),)),
    "rt_expandtabs": ("i", "piiwi", (("pa_str_method", "ipiiii"),)),
    "rt_line_break": ("i", "piioi", (("pa_str_method", "ipiiii"),)),
    "rt_rfind_bytes": ("i", "pipi", (("pa_str_method", "ipiiii"),)),
    "rt_rsplit_space_step": ("i", "pioi", (("pa_str_method", "ipiiii"),)),
}
FALLBACKS = ("pa_str_method",)
POINTER_KERNELS = set(KERNELS)
EXTRA_GUARDS = {
    "rt_justify": {"pa_panic_div0", "pa_panic_overflow"},
    "rt_expandtabs": {"pa_panic_div0", "pa_panic_overflow"},
}

PROBE_C = r"""
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>

typedef const uint8_t* Bytes;
extern int64_t kernel_rt_zfill(Bytes, int64_t, int64_t, int64_t, uint8_t*, int64_t);
extern int64_t kernel_rt_justify(Bytes, int64_t, int64_t, Bytes, int64_t, int64_t, int64_t, uint8_t*, int64_t);
extern int64_t kernel_rt_affix_eq(Bytes, int64_t, Bytes, int64_t, int64_t);
extern int64_t kernel_rt_expandtabs(Bytes, int64_t, int64_t, uint8_t*, int64_t);
extern int64_t kernel_rt_line_break(Bytes, int64_t, int64_t, int64_t*, int64_t);
extern int64_t kernel_rt_rfind_bytes(Bytes, int64_t, Bytes, int64_t);
extern int64_t kernel_rt_rsplit_space_step(Bytes, int64_t, int64_t*, int64_t);

int main(void) {
    long page = sysconf(_SC_PAGESIZE);
    if (page <= 0) return 1;
    uint8_t* mem = mmap(NULL, 5 * page, PROT_NONE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (mem == MAP_FAILED) return 1;
    uint8_t* in = mem + page;
    uint8_t* out = mem + 3 * page;
    if (mprotect(in, page, PROT_READ | PROT_WRITE) ||
        mprotect(out, page, PROT_READ | PROT_WRITE)) return 2;

    long cases = 0;
    /* zfill guard page + measure + short cap. */
    memcpy(in + page - 3, "-42", 3);
    if (mprotect(in, page, PROT_READ)) return 2;
    Bytes zsrc = in + page - 3;
    uint8_t* zdst = out + page - 5;
    if (kernel_rt_zfill(zsrc, 3, 3, 5, NULL, -1) != 5) return 3;
    if (kernel_rt_zfill(zsrc, 3, 3, 5, zdst, 5) != 5 || memcmp(zdst, "-0042", 5)) return 4;
    if (kernel_rt_zfill(zsrc, 3, 3, 5, zdst, 4) != -1) return 5;
    cases++;

    /* justify center odd-width bias and multibyte fill. */
    uint8_t* jdst = out + page - 5;
    if (kernel_rt_justify((Bytes)"hi", 2, 2, (Bytes)"-", 1, 20, 5, NULL, -1) != 5) return 6;
    if (kernel_rt_justify((Bytes)"hi", 2, 2, (Bytes)"-", 1, 20, 5, jdst, 5) != 5 ||
        memcmp(jdst, "--hi-", 5)) return 7;
    if (kernel_rt_justify((Bytes)"hi", 2, 2, (Bytes)"-", 1, 20, 5, jdst, 4) != -1) return 8;
    if (kernel_rt_justify((Bytes)"a", 1, 1, (Bytes)"\xc2\xb7", 2, 20, 4, out, 7) != 7 ||
        memcmp(out, "\xc2\xb7" "a" "\xc2\xb7\xc2\xb7", 7)) return 9;
    cases++;

    /* affix_eq prefix/suffix. */
    if (kernel_rt_affix_eq((Bytes)"foobar", 6, (Bytes)"foo", 3, 0) != 1) return 10;
    if (kernel_rt_affix_eq((Bytes)"foobar", 6, (Bytes)"bar", 3, 1) != 1) return 11;
    if (kernel_rt_affix_eq((Bytes)"foobar", 6, (Bytes)"baz", 3, 1) != 0) return 12;
    cases++;

    /* expandtabs measure, guard page, negative strip, UTF-8 continuation bytes. */
    if (mprotect(in, page, PROT_READ | PROT_WRITE)) return 13;
    const uint8_t et[] = "a\t\xc3\xa9\tb";
    int64_t etn = 6;
    memcpy(in + page - etn, et, (size_t)etn);
    if (mprotect(in, page, PROT_READ)) return 13;
    if (kernel_rt_expandtabs(in + page - etn, etn, 4, NULL, -1) != 10) return 14;
    uint8_t* edst = out + page - 10;
    if (kernel_rt_expandtabs(in + page - etn, etn, 4, edst, 10) != 10 ||
        memcmp(edst, "a   \xc3\xa9   b", 10)) return 15;
    if (kernel_rt_expandtabs(in + page - etn, etn, 4, edst, 9) != -1) return 16;
    if (kernel_rt_expandtabs(in + page - etn, etn, -1, out, 4) != 4 ||
        memcmp(out, "a\xc3\xa9" "b", 4)) return 17;
    cases++;

    /* line_break for CRLF, NEL, LS, PS. */
    int64_t brk[2];
    if (kernel_rt_line_break((Bytes)"ab\r\ncd", 6, 0, brk, 2) != 2 || brk[0] != 2 || brk[1] != 4) return 18;
    if (kernel_rt_line_break((Bytes)"a\xc2\x85" "b", 4, 0, brk, 2) != 2 || brk[0] != 1 || brk[1] != 3) return 19;
    if (kernel_rt_line_break((Bytes)"a\xe2\x80\xa9" "b", 5, 0, brk, 2) != 2 || brk[0] != 1 || brk[1] != 4) return 20;
    if (kernel_rt_line_break((Bytes)"abc", 3, 0, brk, 1) != -1) return 21;
    cases++;

    /* rfind_bytes and rsplit_space_step. */
    if (kernel_rt_rfind_bytes((Bytes)"ababa", 5, (Bytes)"ba", 2) != 3) return 22;
    if (kernel_rt_rfind_bytes((Bytes)"ababa", 5, (Bytes)"zz", 2) != -1) return 23;
    int64_t tok[2];
    if (kernel_rt_rsplit_space_step((Bytes)"  hi  yo  ", 10, tok, 2) != 2 ||
        tok[0] != 6 || tok[1] != 8) return 24;
    if (kernel_rt_rsplit_space_step((Bytes)"  hi  yo  ", 6, tok, 2) != 2 ||
        tok[0] != 2 || tok[1] != 4) return 25;
    if (kernel_rt_rsplit_space_step((Bytes)"   ", 3, tok, 2) != 0) return 26;
    cases++;

    printf("%ld\n", cases);
    return 0;
}
"""


def check_contract():
    signatures.check_signatures(ROOT, {"pa_str_method": ("i", "piiii")})
    assert rs.runtime_entry("pa_str_method").signature == "ipiiii"
    funcs = ast.parse(SOURCE.read_text(encoding="ascii")).body
    assert [getattr(f, "name", None) for f in funcs] == list(KERNELS)
    types = {"i": "int", "f": "float", "u": "u64", "p": "ptr[u8]", "w": "ptr[u8]",
             "q": "ptr[int]", "o": "ptr[int]", "m": "ptr[int]", "g": "ptr[float]",
             "x": "ptr[u32]", "r": "ptr[float]"}
    for f in funcs:
        res, params, _ = KERNELS[f.name]
        assert isinstance(f, ast.FunctionDef) and not f.decorator_list
        assert ast.unparse(f.returns) == types[res]
        assert not any(isinstance(n, ast.Call) for n in ast.walk(f))
        assert [ast.unparse(a.annotation) for a in f.args.args] == [types[c] for c in params]
        if any(c in params for c in "pqwomgxr"):
            rs.check_borrowed_bytes(f, params)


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

        shim_src = work / "shim.c"
        shim_obj = work / "shim.o"
        shim_src.write_text(
            '#include "rt_internal.h"\n'
            'extern int64_t pilot_str_method_extra(PyAdamasStr*, int64_t, int64_t, int64_t, int64_t);\n'
            'extern __typeof__(pa_str_method) original_pa_str_method;\n'
            'int64_t pa_str_method(PyAdamasStr* s, int64_t op, int64_t a0, int64_t a1, int64_t a2) {\n'
            '    if (op == 17 || (op >= 18 && op <= 20) || (op >= 29 && op <= 31) ||\n'
            '        op == 37 || op == 39 || op == 41 || (op >= 42 && op <= 43))\n'
            '        return pilot_str_method_extra(s, op, a0, a1, a2);\n'
            '    return original_pa_str_method(s, op, a0, a1, a2);\n'
            '}\n'
            'extern __typeof__(pa_str_method) pilot_pa_str_method __attribute__((alias("pa_str_method")));\n',
            encoding="ascii")
        rs.run("cc", "-std=gnu11", "-Iruntime", "-O2", "-fno-optimize-sibling-calls",
               "-c", shim_src, "-o", shim_obj)

        table = rs.run("objdump", "-t", rs.REFERENCE).splitlines()
        matches = [ln.split() for ln in table if ln.endswith(" pa_str_method")]
        assert len(matches) == 1 and matches[0][2:4] == ["F", ".text.pa_str_method"] and int(matches[0][0], 16) == 0
        aliases = {"pa_str_method": "pilot_pa_str_method"}
        base = work / "reference.o"
        rs.run("objcopy", "--add-symbol", "original_pa_str_method=.text.pa_str_method:0,global,function",
               "--weaken-symbol=pa_str_method", rs.REFERENCE, base)
        cand = work / "rt.o"
        rs.run("ld", "-r", "-o", cand, base, shim_obj, bridge, *leaves)
        priv = ([f"kernel_{n}" for n in KERNELS]
                + ["pilot_pa_str_method", "pilot_str_method_extra", "original_pa_str_method"])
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
                    for k in KERNELS:
                        assert f"<kernel_{k}>" in code, f"missing kernel_{k} call in {exe}"

        print(f"PASS {MODULE}: probe_cases={probe_cases} oracle_lines={len(want.splitlines())} "
              f"bridge_imports={bridge_imports}")


if __name__ == "__main__":
    build_and_verify()
