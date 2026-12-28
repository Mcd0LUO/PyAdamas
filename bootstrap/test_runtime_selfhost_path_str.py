"""Standalone verification for P2-02 path_str runtime pilot package."""
import ast
from pathlib import Path
import re
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bootstrap"))
import runtime_selfhost as rs  # noqa: E402
import runtime_signatures as signatures  # noqa: E402

MODULE = "path_str"
SOURCE = ROOT / "runtime/selfhost/path_str.py"
BRIDGE = ROOT / "bootstrap/runtime_selfhost_path_str.c"
ORACLE = ROOT / "bootstrap/runtime_selfhost_path_str.py"

KERNELS = {
    "rt_path_isabs": ("i", "pi", (("pa_os_path_isabs", "ip"),)),
    "rt_path_last_slash": ("i", "pi", (("pa_os_path_basename", "pp"), ("pa_os_path_dirname", "pp"), ("pa_os_path_split", "pp"))),
    "rt_path_head_len": ("i", "pi", (("pa_os_path_dirname", "pp"), ("pa_os_path_split", "pp"))),
    "rt_path_splitext_cut": ("i", "pi", (("pa_os_path_splitext", "pp"),)),
    "rt_path_common_len": ("i", "pipii", (("pa_os_path_commonprefix", "pp"),)),
    "rt_path_utf8_lead": ("i", "pii", (("pa_os_path_commonprefix", "pp"),)),
    "rt_path_norm_scan": ("i", "pimi", (("pa_os_path_normpath", "pp"),)),
    "rt_path_norm_write": ("i", "piqiwi", (("pa_os_path_normpath", "pp"),)),
    "rt_path_pure_cut": ("i", "pioi", (("pa_path_name", "pp"), ("pa_path_suffix", "pp"), ("pa_path_stem", "pp"))),
}
FALLBACKS = (
    "pa_os_path_isabs",
    "pa_os_path_basename",
    "pa_os_path_dirname",
    "pa_os_path_split",
    "pa_os_path_splitext",
    "pa_os_path_normpath",
    "pa_os_path_commonprefix",
    "pa_path_name",
    "pa_path_suffix",
    "pa_path_stem",
)
UNCATALOGED = {
    "pa_os_path_isabs": "ip",
    "pa_os_path_basename": "pp",
    "pa_os_path_dirname": "pp",
    "pa_os_path_split": "pp",
    "pa_os_path_splitext": "pp",
    "pa_os_path_normpath": "pp",
    "pa_os_path_commonprefix": "pp",
}
POINTER_KERNELS = set(KERNELS)

PROBE_C = r"""
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>

typedef const uint8_t* Bytes;
extern int64_t kernel_rt_path_isabs(Bytes, int64_t);
extern int64_t kernel_rt_path_last_slash(Bytes, int64_t);
extern int64_t kernel_rt_path_head_len(Bytes, int64_t);
extern int64_t kernel_rt_path_splitext_cut(Bytes, int64_t);
extern int64_t kernel_rt_path_common_len(Bytes, int64_t, Bytes, int64_t, int64_t);
extern int64_t kernel_rt_path_utf8_lead(Bytes, int64_t, int64_t);
extern int64_t kernel_rt_path_norm_scan(Bytes, int64_t, int64_t*, int64_t);
extern int64_t kernel_rt_path_norm_write(Bytes, int64_t, const int64_t*, int64_t, uint8_t*, int64_t);
extern int64_t kernel_rt_path_pure_cut(Bytes, int64_t, int64_t*, int64_t);

static int check_norm(uint8_t* in, uint8_t* out, long page, const char* raw, const char* want) {
    int64_t n = (int64_t)strlen(raw);
    int64_t wn = (int64_t)strlen(want);
    Bytes src = in + page - n;
    if (mprotect(in, page, PROT_READ | PROT_WRITE)) return 1;
    memcpy(in + page - n, raw, (size_t)n);
    if (mprotect(in, page, PROT_READ)) return 1;
    int64_t segs[64];
    int64_t cnt = kernel_rt_path_norm_scan(src, n, segs, 32);
    if (cnt < 0) return 2;
    if (kernel_rt_path_norm_write(src, n, segs, cnt, NULL, -1) != wn) return 3;
    uint8_t* dst = out + page - wn;
    if (kernel_rt_path_norm_write(src, n, segs, cnt, dst, wn) != wn) return 4;
    if (memcmp(dst, want, (size_t)wn)) return 5;
    if (kernel_rt_path_norm_write(src, n, segs, cnt, dst, wn - 1) != -1) return 6;
    return 0;
}

int main(void) {
    long page = sysconf(_SC_PAGESIZE);
    if (page <= 0) return 1;
    uint8_t* mem = mmap(NULL, 5 * page, PROT_NONE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (mem == MAP_FAILED) return 1;
    uint8_t* input = mem + page;
    uint8_t* output = mem + 3 * page;
    if (mprotect(input, page, PROT_READ | PROT_WRITE) ||
        mprotect(output, page, PROT_READ | PROT_WRITE)) return 2;
    if (mprotect(input, page, PROT_READ)) return 2;

    long cases = 0;
    const char* norms[][2] = {
        {"", "."},
        {"/", "/"},
        {"//", "//"},
        {"///", "/"},
        {"///a//b/./c/../d", "/a/b/d"},
        {"//a//b/../c", "//a/c"},
        {"a/b/../../..", ".."},
        {"a/b/../..", "."},
        {"../a/../b", "../b"},
        {"/../../a", "/a"},
    };
    for (size_t i = 0; i < sizeof(norms) / sizeof(norms[0]); ++i) {
        if (check_norm(input, output, page, norms[i][0], norms[i][1])) return 10 + (int)i;
        ++cases;
    }
    /* Slot capacity limit returns -1 so C falls back cleanly. */
    int64_t tiny_segs[2];
    if (kernel_rt_path_norm_scan((Bytes)"a/b", 3, tiny_segs, 1) != -1) return 30;
    if (kernel_rt_path_norm_scan((Bytes)"a", 1, tiny_segs, 1) != 1) return 31;

    /* Guard-page tests for isabs, last_slash, head_len, splitext, common_len, utf8_lead, pure_cut. */
    static const char sample[] = "/dir/..hidden.ext";
    int64_t sn = (int64_t)sizeof(sample) - 1;
    if (mprotect(input, page, PROT_READ | PROT_WRITE)) return 32;
    memcpy(input + page - sn, sample, (size_t)sn);
    if (mprotect(input, page, PROT_READ)) return 32;
    Bytes sp = input + page - sn;
    if (kernel_rt_path_isabs(sp, sn) != 1) return 33;
    if (kernel_rt_path_isabs(sp, 0) != 0) return 34;
    if (kernel_rt_path_last_slash(sp, sn) != 4) return 35;
    if (kernel_rt_path_head_len(sp, 5) != 4) return 36;
    if (kernel_rt_path_splitext_cut(sp, sn) != 13) return 37;
    if (kernel_rt_path_common_len(sp, sn, sp, sn, sn) != sn) return 38;
    int64_t cuts[3];
    if (kernel_rt_path_pure_cut(sp, sn, cuts, 2) != -1) return 39;
    if (kernel_rt_path_pure_cut(sp, sn, cuts, 3) != 3) return 40;
    if (cuts[0] != 5 || cuts[1] != 13 || cuts[2] != sn) return 41;

    /* UTF-8 boundary backoff must not read past size. */
    static const uint8_t u8[] = {0xe7, 0x95, 0x8c};
    if (mprotect(input, page, PROT_READ | PROT_WRITE)) return 42;
    memcpy(input + page - 3, u8, 3);
    if (mprotect(input, page, PROT_READ)) return 42;
    if (kernel_rt_path_utf8_lead(input + page - 3, 3, 3) != 3) return 43;
    if (kernel_rt_path_utf8_lead(input + page - 3, 3, 2) != 0) return 44;
    if (kernel_rt_path_utf8_lead(input + page - 3, 3, 1) != 0) return 45;
    if (kernel_rt_path_utf8_lead(input + page - 3, 3, 0) != 0) return 46;

    /* Leading dots in splitext vs PurePath. */
    static const char dotfile[] = "/a/.bashrc";
    if (kernel_rt_path_splitext_cut((Bytes)dotfile, 10) != 10) return 47;
    if (kernel_rt_path_pure_cut((Bytes)dotfile, 10, cuts, 3) != 3 ||
        cuts[0] != 3 || cuts[1] != 10 || cuts[2] != 10) return 48;
    static const char dbl[] = "/a/..x";
    if (kernel_rt_path_splitext_cut((Bytes)dbl, 6) != 6) return 49;
    if (kernel_rt_path_pure_cut((Bytes)dbl, 6, cuts, 3) != 3 ||
        cuts[0] != 3 || cuts[1] != 4 || cuts[2] != 6) return 50;
    /* All-slash head_len stays root. */
    if (kernel_rt_path_head_len((Bytes)"///", 3) != 3) return 51;
    cases += 10;

    printf("%ld\n", cases);
    return 0;
}
"""


def check_contract():
    rows = {}
    for _, (_, _, publics) in KERNELS.items():
        for public, sig in publics:
            expected = UNCATALOGED.get(public)
            if expected is None:
                expected = rs.runtime_entry(public).signature
            assert expected == sig, (public, sig)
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
    allowed_calls = {"pa_recursion_guard", "pa_raise"}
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
                    origin = ""
                    for ln in code.splitlines():
                        if ln.endswith(">:"):
                            origin = ln.partition("<")[2][:-2]
                        elif "call" in ln:
                            m = re.search(r"\bcallq?\s+[0-9a-f]+ <(\w+)>", ln)
                            if m:
                                need.discard((m[1], origin))
                    assert not need, f"missing wrapper->kernel calls: {need}"

        # Differential check for Path(".") where reference differs from CPython.
        diff_src = work / "diff_path.py"
        diff_src.write_text('from pathlib import Path\np = Path(".")\nprint(p.name, p.suffix, p.stem)\n',
                            encoding="ascii")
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
