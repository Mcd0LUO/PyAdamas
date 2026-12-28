"""Standalone verification for P1-2b list_compare_extra runtime pilot package."""
import ast
from pathlib import Path
import re
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bootstrap"))
import runtime_selfhost as rs  # noqa: E402
import runtime_signatures as signatures  # noqa: E402

MODULE = "list_compare_extra"
SOURCE = ROOT / "runtime/selfhost/list_compare_extra.py"
BRIDGE = ROOT / "bootstrap/runtime_selfhost_list_compare_extra.c"
ORACLE = ROOT / "bootstrap/runtime_selfhost_list_compare_extra.py"

KERNELS = {
    "rt_eq_words": ("i", "qqi", (("pa_list_eq", "ippp"),)),
    "rt_contains_words": ("i", "qii", (("pa_list_contains", "ipii"),)),
}
FALLBACKS = ("pa_list_eq", "pa_list_contains")
POINTER_KERNELS = set(KERNELS)

PROBE_C = r"""
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>

extern int64_t kernel_rt_eq_words(const int64_t*, const int64_t*, int64_t);
extern int64_t kernel_rt_contains_words(const int64_t*, int64_t, int64_t);
extern void* pa_list_new(int64_t, int64_t);
extern void pa_list_append(void*, int64_t, int64_t);
extern void* str_new(const char*, int64_t);
extern int64_t pa_list_eq(void*, void*, void*);
extern int64_t pa_list_contains(void*, int64_t, int64_t);

int main(void) {
    long page = sysconf(_SC_PAGESIZE);
    if (page <= 0) return 1;
    uint8_t* mem = mmap(NULL, 5 * page, PROT_NONE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (mem == MAP_FAILED) return 1;
    uint8_t* p1 = mem + page;
    uint8_t* p2 = mem + 3 * page;
    if (mprotect(p1, page, PROT_READ | PROT_WRITE) ||
        mprotect(p2, page, PROT_READ | PROT_WRITE)) return 2;

    int64_t raw[9] = {0, -1, 2, 3, INT64_MIN, 5, 6, INT64_MAX, 42};
    int64_t* a = (int64_t*)(p1 + page - sizeof(raw));
    int64_t* b = (int64_t*)(p2 + page - sizeof(raw));
    memcpy(a, raw, sizeof(raw));
    memcpy(b, raw, sizeof(raw));
    if (mprotect(p1, page, PROT_READ) || mprotect(p2, page, PROT_READ)) return 2;

    long cases = 0;
    if (kernel_rt_eq_words(a, b, 0) != 1) return 3;
    if (kernel_rt_eq_words(a, b, 9) != 1) return 4;
    if (kernel_rt_eq_words(a + 1, b, 8) != 0) return 5;
    if (kernel_rt_eq_words(a, b, -1) != 0) return 6;
    if (kernel_rt_contains_words(a, 0, 0) != 0) return 7;
    if (kernel_rt_contains_words(a + 8, 1, 42) != 1) return 8;
    if (kernel_rt_contains_words(a, 9, 42) != 1) return 9;
    if (kernel_rt_contains_words(a, 9, INT64_MIN) != 1) return 10;
    if (kernel_rt_contains_words(a, 9, 999) != 0) return 11;
    cases += 9;

    /* Wrapper checks for chain == "i", chain == "x" fallback, and kind == 0/3. */
    void* la = pa_list_new(9, 0);
    void* lb = pa_list_new(9, 0);
    for (int i = 0; i < 9; ++i) {
        pa_list_append(la, raw[i], 0);
        pa_list_append(lb, raw[i], 0);
    }
    void* ci = str_new("i", 1);
    void* cx = str_new("x", 1);
    if (pa_list_eq(la, lb, ci) != 1) return 12;
    if (pa_list_eq(la, lb, cx) != 1) return 13;
    if (pa_list_contains(la, 42, 0) != 1) return 14;
    if (pa_list_contains(la, 999, 0) != 0) return 15;
    if (pa_list_contains(la, 42, 3) != 1) return 16;
    cases += 5;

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
            ("kernel_rt_eq_words", "pa_list_eq"),
            ("kernel_rt_contains_words", "pa_list_contains"),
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
