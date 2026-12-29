"""Standalone verification for P2-07 json_escape helper pilot package."""
import ast
from pathlib import Path
import re
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bootstrap"))
import runtime_selfhost as rs  # noqa: E402
import runtime_signatures as signatures  # noqa: E402

MODULE = "json_escape"
SOURCE = ROOT / "runtime/selfhost/json_escape.py"
BRIDGE = ROOT / "bootstrap/runtime_selfhost_json_escape.c"
ORACLE = ROOT / "bootstrap/runtime_selfhost_json_escape.py"

JSON_PUBLICS = (
    ("pa_json_dumps", "pipiip"),
    ("pa_json_dump", "iippii"),
    ("pa_json_dumps_any", "pii"),
    ("pa_json_dumps_any_flags", "piii"),
    ("pa_json_dump_any", "iipii"),
)
KERNELS = {
    "rt_json_escape": ("i", "piiwi", JSON_PUBLICS),
}
FALLBACKS = tuple(p for p, _ in JSON_PUBLICS)
UNCATALOGED = {
    "pa_json_dumps_any": "pii",
}
POINTER_KERNELS = {"rt_json_escape"}

PROBE_C = r"""
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>

typedef const uint8_t* Bytes;
extern int64_t kernel_rt_json_escape(Bytes, int64_t, int64_t, uint8_t*, int64_t);

static int check(uint8_t* in, uint8_t* out, long page,
                 const uint8_t* raw, int64_t n, int64_t ensure_ascii, const char* want) {
    int64_t wn = (int64_t)strlen(want);
    if (mprotect(in, page, PROT_READ | PROT_WRITE)) return 1;
    if (n) memcpy(in + page - n, raw, (size_t)n);
    if (mprotect(in, page, PROT_READ)) return 1;
    Bytes src = in + page - n;
    uint8_t* dst = out + page - wn;
    if (kernel_rt_json_escape(src, n, ensure_ascii, NULL, -1) != wn) return 2;
    if (kernel_rt_json_escape(src, n, ensure_ascii, dst, wn) != wn) return 3;
    if (memcmp(dst, want, (size_t)wn)) return 4;
    if (kernel_rt_json_escape(src, n, ensure_ascii, dst, wn - 1) != -1) return 5;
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
    const uint8_t c1[] = "";
    if (check(input, output, page, c1, 0, 1, "\"\"")) return 10;
    if (check(input, output, page, c1, 0, 0, "\"\"")) return 11;
    const uint8_t c2[] = "a\"\\\b\f\n\r\t\x00\x1f\x7f";
    if (check(input, output, page, c2, 11, 1, "\"a\\\"\\\\\\b\\f\\n\\r\\t\\u0000\\u001f\\u007f\"")) return 12;
    if (check(input, output, page, c2, 11, 0, "\"a\\\"\\\\\\b\\f\\n\\r\\t\\u0000\\u001f\x7f\"")) return 13;
    const uint8_t c3[] = "\xc3\xa9\xe4\xb8\xad\xf0\x9f\x99\x82";
    if (check(input, output, page, c3, 9, 1, "\"\\u00e9\\u4e2d\\ud83d\\ude42\"")) return 14;
    if (check(input, output, page, c3, 9, 0, "\"\xc3\xa9\xe4\xb8\xad\xf0\x9f\x99\x82\"")) return 15;
    /* Invalid and truncated UTF-8 fallback under ensure_ascii=1 matches jb_str. */
    const uint8_t c4[] = {0xff, 0xc3, 'A', 0xe4, 0xb8};
    if (check(input, output, page, c4, 5, 1, "\"\\u00ff\\u00c3A\\u00e4\\u00b8\"")) return 16;
    if (check(input, output, page, c4, 5, 0, "\"\xff\xc3" "A\xe4\xb8\"")) return 17;
    cases = 8;
    if (kernel_rt_json_escape(input, -1, 1, output, page) != -1) return 18;
    printf("%ld\n", cases);
    return 0;
}
"""


def check_contract():
    rows = {}
    for public, sig in JSON_PUBLICS:
        expected = UNCATALOGED.get(public)
        if expected is None:
            expected = rs.runtime_entry(public).signature
        assert expected == sig, (public, sig, expected)
        rows[public] = (sig[0], sig[1:])
    signatures.check_signatures(ROOT, rows)
    funcs = ast.parse(SOURCE.read_text(encoding="ascii")).body
    assert [getattr(f, "name", None) for f in funcs] == list(KERNELS)
    f = funcs[0]
    assert isinstance(f, ast.FunctionDef) and not f.decorator_list
    assert ast.unparse(f.returns) == "int"
    assert not any(isinstance(n, ast.Call) for n in ast.walk(f))
    assert [ast.unparse(a.annotation) for a in f.args.args] == ["ptr[u8]", "int", "int", "ptr[u8]", "int"]
    rs.check_borrowed_bytes(f, "piiwi")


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
        sym = rs.select_function(rows, "rt_json_escape")
        leaf = work / "rt_json_escape.o"
        old_ptr = "rt_json_escape" in rs.POINTER_KERNELS
        old_guard = rs.CALL_GUARDS.get("rt_json_escape")
        try:
            rs.POINTER_KERNELS.add("rt_json_escape")
            rs.CALL_GUARDS["rt_json_escape"] = {"pa_raise"}
            rs.run("cc", "-c", "-x", "assembler", "-", "-o", leaf,
                   data=extract_leaf(asm.read_text(), sym, "rt_json_escape"))
            rs.check_dependencies({r[0] for r in rs.symbols(leaf, "-u")}, "rt_json_escape")
        finally:
            if not old_ptr:
                rs.POINTER_KERNELS.discard("rt_json_escape")
            if old_guard is None:
                rs.CALL_GUARDS.pop("rt_json_escape", None)
            else:
                rs.CALL_GUARDS["rt_json_escape"] = old_guard
        rs.run("objcopy", f"--redefine-sym={sym}=kernel_rt_json_escape",
               "--globalize-symbol=kernel_rt_json_escape", leaf)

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
        rs.run("ld", "-r", "-o", cand, base, bridge, leaf)
        priv = (["kernel_rt_json_escape", "pilot_json_escape_str"]
                + list(aliases.values()) + [f"original_{p}" for p in FALLBACKS])
        rs.run("objcopy", *(f"--localize-symbol={s}" for s in priv), cand)
        assert sorted(r[:2] for r in exports) == sorted(r[:2] for r in rs.symbols(cand, "-g", "--defined-only"))
        assert sorted(rs.symbols(rs.REFERENCE, "-u")) == sorted(rs.symbols(cand, "-u"))
        rs.check_binding(cand, aliases)

        probe_obj = work / "probe.o"
        probe_src = work / "probe.c"
        probe_exe = work / "probe"
        probe_src.write_text(PROBE_C, encoding="ascii")
        rs.run("objcopy", "--globalize-symbol=kernel_rt_json_escape", cand, probe_obj)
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
                    assert "<kernel_rt_json_escape>" in code, f"missing kernel_rt_json_escape in {exe}"

        print(f"PASS {MODULE}: probe_cases={probe_cases} oracle_lines={len(want.splitlines())} "
              f"bridge_imports={bridge_imports}")


if __name__ == "__main__":
    build_and_verify()
