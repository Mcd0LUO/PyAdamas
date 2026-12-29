"""Standalone verification for str_list_misc runtime pilot package."""
import ast
from pathlib import Path
import re
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bootstrap"))
import runtime_selfhost as rs  # noqa: E402
import runtime_signatures as signatures  # noqa: E402

MODULE = "str_list_misc"
SOURCE = ROOT / "runtime/selfhost/str_list_misc.py"
BRIDGE = ROOT / "bootstrap/runtime_selfhost_str_list_misc.c"
ORACLE = ROOT / "bootstrap/runtime_selfhost_str_list_misc.py"

KERNELS = {
    "rt_find_bytes_fwd": ("i", "pipii", (
        ("pa_find_bytes", "ipipii"), ("pa_str_partition", "pppi"))),
    "rt_find_bytes_rev": ("i", "pipi", (("pa_str_partition", "pppi"),)),
    "rt_zip_first_mismatch": ("i", "qi", (("pa_zip_star_strict", "ppi"),)),
}
FALLBACKS = ("pa_find_bytes", "pa_str_partition", "pa_zip_star_strict")
UNCATALOGED = {"pa_find_bytes": "ipipii"}
POINTER_KERNELS = set(KERNELS)

PROBE_C = r"""
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>

extern int64_t kernel_rt_find_bytes_fwd(const uint8_t*, int64_t, const uint8_t*, int64_t, int64_t);
extern int64_t kernel_rt_find_bytes_rev(const uint8_t*, int64_t, const uint8_t*, int64_t);
extern int64_t kernel_rt_zip_first_mismatch(const int64_t*, int64_t);
extern int64_t pa_find_bytes(const char*, int64_t, const char*, int64_t, int64_t);

int main(void) {
    long page = sysconf(_SC_PAGESIZE);
    if (page <= 0) return 1;
    uint8_t* mem = mmap(NULL, 5 * page, PROT_NONE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (mem == MAP_FAILED) return 1;
    uint8_t* ro = mem + page;
    uint8_t* qw = mem + 3 * page;
    if (mprotect(ro, page, PROT_READ | PROT_WRITE) ||
        mprotect(qw, page, PROT_READ | PROT_WRITE)) return 2;

    long cases = 0;
    const char* h = "ab::cd::ef";
    int64_t hn = (int64_t)strlen(h);
    uint8_t* hp = ro + page - hn; memcpy(hp, h, (size_t)hn);
    uint8_t* np = hp - 2; memcpy(np, "::", 2);
    if (kernel_rt_find_bytes_fwd(hp, hn, np, 2, 0) != 2) return 3;
    if (kernel_rt_find_bytes_fwd(hp, hn, np, 2, 3) != 6) return 4;
    if (kernel_rt_find_bytes_rev(hp, hn, np, 2) != 6) return 5;
    if (pa_find_bytes(h, hn, "::", 2, 3) != 6) return 6;
    if (kernel_rt_find_bytes_rev(hp, hn, np, 12) != -1) return 7;
    cases += 5;

    int64_t* lp = (int64_t*)(qw + page - 3 * 8);
    lp[0] = 3; lp[1] = 3; lp[2] = 3;
    if (kernel_rt_zip_first_mismatch(lp, 3) != 0) return 8;
    lp[2] = 2;
    if (kernel_rt_zip_first_mismatch(lp, 3) != 3) return 9;
    cases += 2;

    printf("%ld\n", cases);
    return 0;
}
"""


def check_borrowed(f, params):
    pointers = {a.arg: t for a, t in zip(f.args.args, params) if t in "pq"}
    for node in ast.walk(f):
        if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name):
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
    types = {"i": "int", "p": "ptr[u8]", "q": "ptr[int]"}
    for f in funcs:
        res, params, _ = KERNELS[f.name]
        assert isinstance(f, ast.FunctionDef) and not f.decorator_list
        assert ast.unparse(f.returns) == types[res]
        assert not any(isinstance(n, ast.Call) for n in ast.walk(f))
        assert [ast.unparse(a.annotation) for a in f.args.args] == [types[c] for c in params]
        check_borrowed(f, params)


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
            ("kernel_rt_find_bytes_fwd", "pa_find_bytes"),
            ("kernel_rt_find_bytes_fwd", "pa_str_partition"),
            ("kernel_rt_find_bytes_rev", "pa_str_partition"),
            ("kernel_rt_zip_first_mismatch", "pa_zip_star_strict"),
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
