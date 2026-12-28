"""Standalone verification for P1-1a list_slice runtime pilot package."""
import ast
from pathlib import Path
import re
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bootstrap"))
import runtime_selfhost as rs  # noqa: E402
import runtime_signatures as signatures  # noqa: E402

MODULE = "list_slice"
SOURCE = ROOT / "runtime/selfhost/list_slice.py"
BRIDGE = ROOT / "bootstrap/runtime_selfhost_list_slice.c"
ORACLE = ROOT / "bootstrap/runtime_selfhost_list_slice.py"

KERNELS = {
    "rt_copy_words": ("i", "qioi", (("pa_list_copy", "pp"), ("pa_list_extend", "vpp"))),
    "rt_repeat_words": ("i", "qiioi", (("pa_list_repeat", "ppi"),)),
    "rt_repeat_inplace_words": ("i", "mii", (("pa_list_inplace_repeat", "vpi"),)),
    "rt_slice_bounds": ("i", "iiiioi", (("pa_list_slice", "ppiii"),)),
    "rt_slice_copy_words": ("i", "qiiioi", (("pa_list_slice", "ppiii"),)),
    "rt_shift_right_words": ("i", "mii", (("pa_list_insert", "vpiii"),)),
    "rt_shift_left_words": ("i", "mii", (("pa_list_del_index", "vpi"),)),
}
FALLBACKS = (
    "pa_list_repeat",
    "pa_list_copy",
    "pa_list_slice",
    "pa_list_extend",
    "pa_list_insert",
    "pa_list_del_index",
    "pa_list_inplace_repeat",
)
POINTER_KERNELS = {k for k, (_, args, _) in KERNELS.items() if any(c in args for c in "pqwomgxr")}
EXTRA_GUARDS = {
    "rt_repeat_words": {"pa_panic_div0", "pa_panic_overflow"},
    "rt_slice_bounds": {"pa_panic_div0", "pa_panic_overflow"},
}

PROBE_C = r"""
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>

extern int64_t kernel_rt_copy_words(const int64_t*, int64_t, int64_t*, int64_t);
extern int64_t kernel_rt_repeat_words(const int64_t*, int64_t, int64_t, int64_t*, int64_t);
extern int64_t kernel_rt_repeat_inplace_words(int64_t*, int64_t, int64_t);
extern int64_t kernel_rt_slice_bounds(int64_t, int64_t, int64_t, int64_t, int64_t*, int64_t);
extern int64_t kernel_rt_slice_copy_words(const int64_t*, int64_t, int64_t, int64_t, int64_t*, int64_t);
extern int64_t kernel_rt_shift_right_words(int64_t*, int64_t, int64_t);
extern int64_t kernel_rt_shift_left_words(int64_t*, int64_t, int64_t);

int main(void) {
    long page = sysconf(_SC_PAGESIZE);
    if (page <= 0) return 1;
    uint8_t* mem = mmap(NULL, 5 * page, PROT_NONE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (mem == MAP_FAILED) return 1;
    uint8_t* in_page = mem + page;
    uint8_t* out_page = mem + 3 * page;
    if (mprotect(in_page, page, PROT_READ | PROT_WRITE) ||
        mprotect(out_page, page, PROT_READ | PROT_WRITE)) return 2;

    long cases = 0;
    int64_t* src = (int64_t*)(in_page + page - 16 * 8);
    for (int i = 0; i < 16; ++i) src[i] = i * 10 + 1;
    if (mprotect(in_page, page, PROT_READ)) return 2;
    int64_t* dst = (int64_t*)(out_page + page - 16 * 8);

    if (kernel_rt_copy_words(src, 16, dst, 15) != -1) return 3;
    if (kernel_rt_copy_words(src, 16, dst, 16) != 16 || memcmp(src, dst, 16 * 8)) return 4;
    if (kernel_rt_repeat_words(src, 4, 4, dst, 15) != -1) return 5;
    if (kernel_rt_repeat_words(src, 4, 4, dst, 16) != 16) return 6;
    for (int r = 0; r < 4; ++r)
        if (memcmp(dst + r * 4, src, 4 * 8)) return 7;
    if (kernel_rt_repeat_words(src, 1000000, 1000000, dst, 16) != -1) return 8;
    cases += 3;

    int64_t b[4];
    if (kernel_rt_slice_bounds(10, 0, 10, 0, b, 4) != -2) return 9;
    if (kernel_rt_slice_bounds(10, 0, 10, 1, b, 3) != -1) return 10;
    if (kernel_rt_slice_bounds(10, INT64_MIN, INT64_MIN, -1, b, 4) != 4 ||
        b[0] != 9 || b[1] != -1 || b[2] != -1 || b[3] != 10) return 11;
    if (kernel_rt_slice_copy_words(src, 15, -1, -2, dst, 7) != -1) return 12;
    if (kernel_rt_slice_copy_words(src, 15, -1, -2, dst, 8) != 8) return 13;
    for (int i = 0; i < 8; ++i)
        if (dst[i] != src[15 - 2 * i]) return 14;
    cases += 4;

    int64_t* rw = (int64_t*)(out_page + page - 16 * 8);
    for (int i = 0; i < 4; ++i) rw[i] = i + 100;
    if (kernel_rt_repeat_inplace_words(rw, 4, 4) != 16) return 15;
    for (int r = 0; r < 4; ++r)
        for (int i = 0; i < 4; ++i)
            if (rw[r * 4 + i] != i + 100) return 16;
    for (int i = 0; i < 12; ++i) rw[i] = i;
    if (kernel_rt_shift_right_words(rw, 12, 3) != 9) return 17;
    if (rw[4] != 3 || rw[12] != 11) return 18;
    if (kernel_rt_shift_left_words(rw, 13, 3) != 9) return 19;
    for (int i = 0; i < 12; ++i)
        if (rw[i] != i) return 20;
    cases += 3;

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
    allowed_calls = {"pa_recursion_guard"} | ({"pa_raise"} if name in POINTER_KERNELS else set()) | EXTRA_GUARDS.get(name, set())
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
                    need = {(f"kernel_{k}", pub) for k, (_, _, pubs) in KERNELS.items() for pub, _ in pubs}
                    origin = ""
                    for ln in code.splitlines():
                        if ln.endswith(">:"):
                            origin = ln.partition("<")[2][:-2]
                        elif "call" in ln:
                            m = re.search(r"\bcallq?\s+[0-9a-f]+ <(\w+)>", ln)
                            if m:
                                need.discard((m[1], origin))
                    assert not need, f"missing wrapper->kernel calls: {need}"

        # Differential check for exact IndexError message parity with reference.
        diff_src = work / "diff_list.py"
        diff_src.write_text(
            'xs: list[int] = [0, 1, 2]\n'
            'try:\n    del xs[100]\n'
            'except IndexError as e:\n    print(str(e))\n',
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
