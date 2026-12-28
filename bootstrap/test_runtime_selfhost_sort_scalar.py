"""Standalone verification for P1-2a sort_scalar runtime pilot package."""
import ast
from pathlib import Path
import re
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bootstrap"))
import runtime_selfhost as rs  # noqa: E402
import runtime_signatures as signatures  # noqa: E402

MODULE = "sort_scalar"
SOURCE = ROOT / "runtime/selfhost/sort_scalar.py"
BRIDGE = ROOT / "bootstrap/runtime_selfhost_sort_scalar.c"
ORACLE = ROOT / "bootstrap/runtime_selfhost_sort_scalar.py"

KERNELS = {
    "rt_sort_i64": ("i", "mi", (("pa_list_sort", "vpip"), ("pa_list_sort_by_inplace", "vppip"))),
    "rt_sort_u64": ("i", "mi", (("pa_list_sort", "vpip"), ("pa_list_sort_by_inplace", "vppip"))),
    "rt_minmax_i64": ("i", "qii", (("pa_minmax_by_keys", "ippipi"),)),
}
FALLBACKS = (
    "pa_list_sort",
    "pa_list_sort_by_inplace",
    "pa_minmax_by_keys",
)
POINTER_KERNELS = set(KERNELS)
EXTRA_GUARDS = {
    "rt_sort_i64": {"pa_panic_div0", "pa_panic_overflow"},
    "rt_sort_u64": {"pa_panic_div0", "pa_panic_overflow"},
}

PROBE_C = r"""
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>

typedef struct {
    int64_t len;
    int64_t cap;
    int64_t* data;
    int64_t elem_kind;
    uint64_t* heap_bits;
    int64_t bits_cap;
} List;

extern int64_t kernel_rt_sort_i64(int64_t*, int64_t);
extern int64_t kernel_rt_sort_u64(int64_t*, int64_t);
extern int64_t kernel_rt_minmax_i64(const int64_t*, int64_t, int64_t);

extern void* pa_list_new(int64_t, int64_t);
extern void pa_list_append(void*, int64_t, int64_t);
extern void pa_list_sort(void*, int64_t, void*);
extern void pa_list_sort_by_inplace(void*, void*, int64_t, void*);
extern int64_t pa_minmax_by_keys(void*, void*, int64_t, void*, int64_t);

static int cmp_i64(const void* a, const void* b) {
    int64_t x = *(const int64_t*)a, y = *(const int64_t*)b;
    return (x > y) - (x < y);
}

static int cmp_u64(const void* a, const void* b) {
    uint64_t x = *(const uint64_t*)a, y = *(const uint64_t*)b;
    return (x > y) - (x < y);
}

int main(void) {
    long page = sysconf(_SC_PAGESIZE);
    if (page <= 0) return 1;
    uint8_t* mem = mmap(NULL, 5 * page, PROT_NONE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (mem == MAP_FAILED) return 1;
    uint8_t* page_rw = mem + page;
    uint8_t* page_ro = mem + 3 * page;
    if (mprotect(page_rw, page, PROT_READ | PROT_WRITE) ||
        mprotect(page_ro, page, PROT_READ | PROT_WRITE)) return 2;

    long cases = 0;
    int lens[] = {0, 1, 2, 7, 8, 9, 64, 257};
    for (size_t li = 0; li < sizeof(lens) / sizeof(lens[0]); ++li) {
        int n = lens[li];
        int64_t* a = (int64_t*)(page_rw + page - (n > 0 ? n * 8 : 8));
        int64_t* b = n > 0 ? (int64_t*)malloc((size_t)n * sizeof(int64_t)) : NULL;
        if (n > 0 && !b) return 9;
        for (int i = 0; i < n; ++i) {
            int64_t v = (i % 5 == 0) ? (int64_t)INT64_MIN + i :
                        (i % 5 == 1) ? (int64_t)INT64_MAX - i :
                        (int64_t)((i * 1103515245ULL + 12345ULL) ^ 0x8000000000000000ULL);
            a[i] = v;
            b[i] = v;
        }
        qsort(b, (size_t)n, sizeof(int64_t), cmp_i64);
        if (kernel_rt_sort_i64(a, n) != n) return 10 + (int)li;
        if (n && memcmp(a, b, (size_t)n * 8)) return 20 + (int)li;
        ++cases;

        for (int i = 0; i < n; ++i) {
            uint64_t uv = (i == 0) ? UINT64_MAX :
                          (i == 1) ? (1ULL << 63) :
                          (i == 2) ? (uint64_t)INT64_MAX :
                          (i == 3) ? 0ULL :
                          ((uint64_t)i * 2654435761ULL) ^ ((uint64_t)(i & 1) << 63);
            a[i] = (int64_t)uv;
            b[i] = (int64_t)uv;
        }
        qsort(b, (size_t)n, sizeof(int64_t), cmp_u64);
        if (kernel_rt_sort_u64(a, n) != n) return 30 + (int)li;
        if (n && memcmp(a, b, (size_t)n * 8)) return 40 + (int)li;
        free(b);
        ++cases;
    }

    /* Read-only guard page check for rt_minmax_i64 including tie-breaking. */
    int64_t keys_raw[10] = {5, 1, 9, 1, 9, 2, 8, 3, 7, 4};
    int64_t* kp = (int64_t*)(page_ro + page - sizeof(keys_raw));
    memcpy(kp, keys_raw, sizeof(keys_raw));
    if (mprotect(page_ro, page, PROT_READ)) return 50;
    if (kernel_rt_minmax_i64(kp, 0, 0) != -1) return 51;
    if (kernel_rt_minmax_i64(kp, 10, 0) != 1) return 52;
    if (kernel_rt_minmax_i64(kp, 10, 1) != 2) return 53;
    cases += 3;

    /* Wrapper checks: u64 sort (kind=5) and non-aliased sort_by fallback (dst != keys). */
    void* lu = pa_list_new(10, 0);
    uint64_t uvals[10] = {UINT64_MAX, 5, (1ULL << 63), 0, 1, (uint64_t)INT64_MAX, 9, 2, 100, 3};
    for (int i = 0; i < 10; ++i) pa_list_append(lu, (int64_t)uvals[i], 0);
    pa_list_sort(lu, 5, NULL);
    qsort(uvals, 10, sizeof(uint64_t), cmp_u64);
    if (memcmp(((List*)lu)->data, uvals, sizeof(uvals))) return 54;

    void* dst = pa_list_new(9, 0);
    void* keys = pa_list_new(9, 0);
    for (int i = 0; i < 9; ++i) {
        pa_list_append(dst, i + 100, 0);
        pa_list_append(keys, 9 - i, 0);
    }
    pa_list_sort_by_inplace(dst, keys, 0, NULL);
    if (((List*)dst)->data[0] != 108 || ((List*)dst)->data[8] != 100) return 55;
    if (pa_minmax_by_keys(dst, keys, 0, NULL, 0) != 100) return 56;
    if (pa_minmax_by_keys(dst, keys, 0, NULL, 1) != 108) return 57;
    cases += 4;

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
            ("kernel_rt_sort_i64", "pa_list_sort"),
            ("kernel_rt_sort_u64", "pa_list_sort"),
            ("kernel_rt_sort_i64", "pa_list_sort_by_inplace"),
            ("kernel_rt_sort_u64", "pa_list_sort_by_inplace"),
            ("kernel_rt_minmax_i64", "pa_minmax_by_keys"),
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

        # Differential check for exact ValueError messages matching rt_sort.c.
        diff_src = work / "diff_mm.py"
        diff_src.write_text(
            'empty: list[str] = []\n'
            'try:\n    print(min(empty, key=len))\n'
            'except ValueError as e:\n    print(str(e))\n'
            'try:\n    print(max(empty, key=len))\n'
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
