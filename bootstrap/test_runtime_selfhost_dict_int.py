"""Standalone verification for P1-3a dict_int runtime pilot package."""
import ast
from pathlib import Path
import re
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bootstrap"))
import runtime_selfhost as rs  # noqa: E402
import runtime_signatures as signatures  # noqa: E402

MODULE = "dict_int"
SOURCE = ROOT / "runtime/selfhost/dict_int.py"
BRIDGE = ROOT / "bootstrap/runtime_selfhost_dict_int.c"
ORACLE = ROOT / "bootstrap/runtime_selfhost_dict_int.py"

KERNELS = {
    "rt_mix64": ("u", "u", (("pa_dict_contains", "ipi"), ("pa_dict_get", "ipi"), ("pa_dict_get_or", "ipii"))),
    "rt_dict_lookup_i64": ("i", "xqiii", (("pa_dict_contains", "ipi"), ("pa_dict_get", "ipi"), ("pa_dict_get_or", "ipii"))),
}
FALLBACKS = ("pa_dict_contains", "pa_dict_get", "pa_dict_get_or")
POINTER_KERNELS = {"rt_dict_lookup_i64"}

PROBE_C = r"""
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>

extern uint64_t kernel_rt_mix64(uint64_t);
extern int64_t kernel_rt_dict_lookup_i64(uint32_t*, const int64_t*, int64_t, int64_t, int64_t);

static uint64_t ref_mix64(uint64_t x) {
    x ^= x >> 30;
    x *= 0xbf58476d1ce4e5b9ull;
    x ^= x >> 27;
    x *= 0x94d049bb133111ebull;
    x ^= x >> 31;
    return x ? x : 1;
}

int main(void) {
    long page = sysconf(_SC_PAGESIZE);
    if (page <= 0) return 1;
    uint8_t* mem = mmap(NULL, 5 * page, PROT_NONE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (mem == MAP_FAILED) return 1;
    uint8_t* idx_page = mem + page;
    uint8_t* ent_page = mem + 3 * page;
    if (mprotect(idx_page, page, PROT_READ | PROT_WRITE) ||
        mprotect(ent_page, page, PROT_READ | PROT_WRITE)) return 2;

    long cases = 0;
    uint64_t tests[] = {0, 1, 42, 65535, 65536, UINT64_MAX, 0x8000000000000000ull};
    for (size_t i = 0; i < sizeof(tests) / sizeof(tests[0]); ++i) {
        if (kernel_rt_mix64(tests[i]) != ref_mix64(tests[i])) return 3 + (int)i;
        ++cases;
    }

    uint32_t* idx = (uint32_t*)(idx_page + page - 8 * 4);
    int64_t* ent = (int64_t*)(ent_page + page - 4 * 32);
    memset(idx, 0, 8 * 4);
    memset(ent, 0, 4 * 32);
    /* Put a tombstone at slot 0 to verify linear probing skips 0xFFFFFFFF. */
    uint64_t h1 = ref_mix64(17);
    uint64_t h2 = ref_mix64(99);
    idx[h1 & 7] = 0xFFFFFFFFu;
    idx[(h1 + 1) & 7] = (uint32_t)(((h1 >> 56) << 24) | 1u);
    ent[0] = (int64_t)h1;
    ent[1] = 17;
    ent[2] = 510;
    idx[(h2 + 0) & 7] = (idx[(h2 + 0) & 7] == 0)
        ? (uint32_t)(((h2 >> 56) << 24) | 2u)
        : idx[(h2 + 0) & 7];
    int s2 = (int)(h2 & 7);
    while (idx[s2] != 0 && idx[s2] != (uint32_t)(((h2 >> 56) << 24) | 2u)) s2 = (s2 + 1) & 7;
    idx[s2] = (uint32_t)(((h2 >> 56) << 24) | 2u);
    ent[4] = (int64_t)h2;
    ent[5] = 99;
    ent[6] = 990;
    if (mprotect(idx_page, page, PROT_READ) || mprotect(ent_page, page, PROT_READ)) return 20;

    if (kernel_rt_dict_lookup_i64(idx, ent, 8, 17, (int64_t)h1) != 0) return 21;
    if (kernel_rt_dict_lookup_i64(idx, ent, 8, 99, (int64_t)h2) != 1) return 22;
    if (kernel_rt_dict_lookup_i64(idx, ent, 8, 123, (int64_t)ref_mix64(123)) != -1) return 23;
    if (kernel_rt_dict_lookup_i64(idx, ent, 7, 17, (int64_t)h1) != -1) return 24;
    cases += 4;

    printf("%ld\n", cases);
    return 0;
}
"""


def check_borrowed(f, params):
    pointers = {a.arg: t for a, t in zip(f.args.args, params) if t in "pqwomgxr"}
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
             "x": "ptr[u32]", "r": "ptr[float]"}
    for f in funcs:
        res, params, _ = KERNELS[f.name]
        assert isinstance(f, ast.FunctionDef) and not f.decorator_list
        assert ast.unparse(f.returns) == types[res]
        assert not any(isinstance(n, ast.Call) for n in ast.walk(f))
        assert [ast.unparse(a.annotation) for a in f.args.args] == [types[c] for c in params]
        if any(c in params for c in "pqwomgxr"):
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
            assert len(matches) == 1 and matches[0][2:4] == ["F", sec] and int(matches[0][0], 16) == 0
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
                    for pair in (("kernel_rt_mix64", "lookup_small_int_fast"),
                                 ("kernel_rt_dict_lookup_i64", "lookup_small_int_fast")):
                        pass
                    assert "<kernel_rt_mix64>" in code and "<kernel_rt_dict_lookup_i64>" in code

        print(f"PASS {MODULE}: probe_cases={probe_cases} oracle_lines={len(want.splitlines())} "
              f"bridge_imports={bridge_imports}")


if __name__ == "__main__":
    build_and_verify()
