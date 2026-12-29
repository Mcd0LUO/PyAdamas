"""Standalone verification for json_parser runtime pilot package."""
import ast
from pathlib import Path
import re
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bootstrap"))
import runtime_selfhost as rs  # noqa: E402
import runtime_signatures as signatures  # noqa: E402

MODULE = "json_parser"
SOURCE = ROOT / "runtime/selfhost/json_parser.py"
BRIDGE = ROOT / "bootstrap/runtime_selfhost_json_parser.c"
ORACLE = ROOT / "bootstrap/runtime_selfhost_json_parser.py"

PUBLICS = (
    ("pa_json_loads", "ipp"),
    ("pa_json_parse", "ip"),
    ("pa_json_load", "ip"),
)
KERNELS = {
    "rt_jp_ws": ("i", "pii", PUBLICS),
    "rt_jp_num_scan": ("i", "pii", PUBLICS),
    "rt_jp_hex4": ("i", "pii", PUBLICS),
    "rt_jp_str_measure": ("i", "piioi", PUBLICS),
    "rt_jp_str_unescape": ("i", "piiwi", PUBLICS),
}
FALLBACKS = ("pa_json_loads", "pa_json_parse", "pa_json_load")
POINTER_KERNELS = set(KERNELS)

PROBE_C = r"""
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>

extern int64_t kernel_rt_jp_ws(const uint8_t*, int64_t, int64_t);
extern int64_t kernel_rt_jp_num_scan(const uint8_t*, int64_t, int64_t);
extern int64_t kernel_rt_jp_hex4(const uint8_t*, int64_t, int64_t);
extern int64_t kernel_rt_jp_str_measure(const uint8_t*, int64_t, int64_t, int64_t*, int64_t);
extern int64_t kernel_rt_jp_str_unescape(const uint8_t*, int64_t, int64_t, uint8_t*, int64_t);

int main(void) {
    long page = sysconf(_SC_PAGESIZE);
    if (page <= 0) return 1;
    uint8_t* mem = mmap(NULL, 7 * page, PROT_NONE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (mem == MAP_FAILED) return 1;
    uint8_t* ro = mem + page;
    uint8_t* ow = mem + 3 * page;
    uint8_t* ch = mem + 5 * page;
    if (mprotect(ro, page, PROT_READ | PROT_WRITE) ||
        mprotect(ow, page, PROT_READ | PROT_WRITE) ||
        mprotect(ch, page, PROT_READ | PROT_WRITE)) return 2;

    long cases = 0;
    const char* s1 = " \t\r\n-12.3e+4";
    int64_t n1 = (int64_t)strlen(s1);
    uint8_t* p1 = ro + page - n1; memcpy(p1, s1, (size_t)n1);
    if (kernel_rt_jp_ws(p1, n1, 0) != 4) return 3;
    if (kernel_rt_jp_num_scan(p1, n1, 4) != ((8 << 1) | 1)) return 4;
    const char* s2 = "0.x";
    uint8_t* p2 = ro + page - 3; memcpy(p2, s2, 3);
    if (kernel_rt_jp_num_scan(p2, 3, 0) != (1 << 1)) return 5;
    cases += 3;

    const char* h1 = "1aF9zz";
    uint8_t* ph = ro + page - 6; memcpy(ph, h1, 6);
    if (kernel_rt_jp_hex4(ph, 6, 0) != 0x1af9) return 6;
    if (kernel_rt_jp_hex4(ph, 6, 2) != -1) return 7;
    if (kernel_rt_jp_hex4(ph, 6, 3) != -1) return 8;
    cases += 3;

    const char* js = "\"a\\n\\u4e2d\\ud83d\\ude42\"";
    int64_t jn = (int64_t)strlen(js);
    uint8_t* pj = ro + page - jn; memcpy(pj, js, (size_t)jn);
    int64_t* info = (int64_t*)(ow + page - 3 * 8);
    if (kernel_rt_jp_str_measure(pj, jn, 0, info, 3) != 1) return 9;
    if (info[0] != jn - 1 || info[1] != 9 || info[2] != 1) return 10;
    uint8_t* out = ch + page - 9;
    if (kernel_rt_jp_str_unescape(pj, 1, info[0], out, 9) != 9) return 11;
    const uint8_t want[9] = {'a', '\n', 0xe4, 0xb8, 0xad, 0xf0, 0x9f, 0x99, 0x82};
    if (memcmp(out, want, 9)) return 12;
    if (kernel_rt_jp_str_unescape(pj, 1, info[0], out, 8) != -1) return 13;
    const char* bad = "\"\\ud83d\"";
    uint8_t* pb = ro + page - 8; memcpy(pb, bad, 8);
    if (kernel_rt_jp_str_measure(pb, 8, 0, info, 3) != 0) return 14;
    cases += 5;

    printf("%ld\n", cases);
    return 0;
}
"""


def check_borrowed(f, params):
    if "w" in params and (params.count("w") != 1 or not params.endswith("wi")):
        raise ValueError("expected one byte output pointer followed by capacity")
    if "o" in params and (params.count("o") != 1 or not params.endswith("oi")):
        raise ValueError("expected one word output pointer followed by capacity")
    stores = {node.targets[0] for node in ast.walk(f)
              if isinstance(node, ast.Assign) and len(node.targets) == 1}
    pointers = {a.arg: t for a, t in zip(f.args.args, params) if t in "pwo"}
    for node in ast.walk(f):
        if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name):
            mode = pointers.get(node.value.id)
            if mode in ("w", "o"):
                assert node in stores and not isinstance(node.slice, ast.Slice)
            else:
                assert isinstance(node.ctx, ast.Load)
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.Name) and child.id in pointers:
                assert isinstance(node, ast.Subscript) and node.value is child


def check_contract():
    rows = {}
    for public, sig in PUBLICS:
        assert rs.runtime_entry(public).signature == sig, (public, sig)
        rows[public] = (sig[0], sig[1:])
    signatures.check_signatures(ROOT, rows)
    funcs = ast.parse(SOURCE.read_text(encoding="ascii")).body
    assert [getattr(f, "name", None) for f in funcs] == list(KERNELS)
    types = {"i": "int", "p": "ptr[u8]", "w": "ptr[u8]", "o": "ptr[int]"}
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
        found = {k for k in KERNELS if f"<kernel_{k}>" in pcode}
        assert found == set(KERNELS), f"missing kernels in disassembly: {set(KERNELS) - found}"

        print(f"PASS {MODULE}: probe_cases={probe_cases} oracle_lines={len(want.splitlines())} "
              f"bridge_imports={bridge_imports}")


if __name__ == "__main__":
    build_and_verify()
