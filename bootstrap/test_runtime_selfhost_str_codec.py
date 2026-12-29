"""Standalone verification for str_codec runtime pilot package."""
import ast
from pathlib import Path
import re
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bootstrap"))
import runtime_selfhost as rs  # noqa: E402
import runtime_signatures as signatures  # noqa: E402

MODULE = "str_codec"
SOURCE = ROOT / "runtime/selfhost/str_codec.py"
BRIDGE = ROOT / "bootstrap/runtime_selfhost_str_codec.c"
ORACLE = ROOT / "bootstrap/runtime_selfhost_str_codec.py"

KERNELS = {
    "rt_codec_is_ascii": ("i", "pi", (
        ("pa_bytes_decode", "pp"),
        ("pa_bytes_decode_ex", "pppp"),
        ("pa_str_encode_ex", "pppp"),
    )),
    "rt_codec_enc_id": ("i", "pi", (
        ("pa_bytes_decode_ex", "pppp"),
        ("pa_str_encode_ex", "pppp"),
    )),
    "rt_codec_latin1_to_utf8": ("i", "piwi", (("pa_bytes_decode_ex", "pppp"),)),
    "rt_codec_decode_core": ("i", "piiiwi", (
        ("pa_bytes_decode", "pp"),
        ("pa_bytes_decode_ex", "pppp"),
    )),
}
FALLBACKS = (
    "pa_bytes_decode",
    "pa_bytes_decode_ex",
    "pa_str_encode_ex",
)
POINTER_KERNELS = set(KERNELS)

PROBE_C = r"""
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>

extern int64_t kernel_rt_codec_is_ascii(const uint8_t*, int64_t);
extern int64_t kernel_rt_codec_enc_id(const uint8_t*, int64_t);
extern int64_t kernel_rt_codec_latin1_to_utf8(const uint8_t*, int64_t, uint8_t*, int64_t);
extern int64_t kernel_rt_codec_decode_core(const uint8_t*, int64_t, int64_t, int64_t, uint8_t*, int64_t);

int main(void) {
    long page = sysconf(_SC_PAGESIZE);
    if (page <= 0) return 1;
    uint8_t* mem = mmap(NULL, 5 * page, PROT_NONE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (mem == MAP_FAILED) return 1;
    uint8_t* ro = mem + page;
    uint8_t* rw = mem + 3 * page;
    if (mprotect(ro, page, PROT_READ | PROT_WRITE) ||
        mprotect(rw, page, PROT_READ | PROT_WRITE)) return 2;

    long cases = 0;
    const char* e1 = "utf-8";
    const char* e2 = "us_ascii";
    const char* e3 = "iso-8859_1";
    const char* e4 = "utf-16";
    uint8_t* p1 = ro + page - 5; memcpy(p1, e1, 5);
    if (kernel_rt_codec_enc_id(p1, 5) != 1) return 3;
    uint8_t* p2 = ro + page - 8; memcpy(p2, e2, 8);
    if (kernel_rt_codec_enc_id(p2, 8) != 2) return 4;
    uint8_t* p3 = ro + page - 10; memcpy(p3, e3, 10);
    if (kernel_rt_codec_enc_id(p3, 10) != 3) return 5;
    uint8_t* p4 = ro + page - 6; memcpy(p4, e4, 6);
    if (kernel_rt_codec_enc_id(p4, 6) != 0) return 6;
    cases += 4;

    const uint8_t raw_l1[4] = {'a', 0xe9, 0xff, 'z'};
    uint8_t* lp = ro + page - 4; memcpy(lp, raw_l1, 4);
    if (kernel_rt_codec_is_ascii(lp, 4) != 0) return 7;
    if (kernel_rt_codec_is_ascii(lp, 1) != 1) return 8;
    int64_t need = kernel_rt_codec_latin1_to_utf8(lp, 4, NULL, -1);
    if (need != 6) return 9;
    uint8_t* out = rw + page - 6;
    if (kernel_rt_codec_latin1_to_utf8(lp, 4, out, 6) != 6) return 10;
    const uint8_t want_l1[6] = {'a', 0xc3, 0xa9, 0xc3, 0xbf, 'z'};
    if (memcmp(out, want_l1, 6)) return 11;
    if (kernel_rt_codec_latin1_to_utf8(lp, 4, out, 5) != -1) return 12;
    cases += 5;

    const uint8_t raw_u8[6] = {'a', 0xc3, 0xa9, 0xff, 0xe4, 'z'};
    uint8_t* up = ro + page - 6; memcpy(up, raw_u8, 6);
    if (kernel_rt_codec_decode_core(up, 6, 1, 0, NULL, -1) != -1) return 13;
    if (kernel_rt_codec_decode_core(up, 6, 1, 2, NULL, -1) != 4) return 14;
    uint8_t* uout = rw + page - 10;
    if (kernel_rt_codec_decode_core(up, 6, 1, 1, NULL, -1) != 10) return 15;
    if (kernel_rt_codec_decode_core(up, 6, 1, 1, uout, 10) != 10) return 16;
    const uint8_t want_rep[10] = {'a', 0xc3, 0xa9, 0xef, 0xbf, 0xbd, 0xef, 0xbf, 0xbd, 'z'};
    if (memcmp(uout, want_rep, 10)) return 17;
    if (kernel_rt_codec_decode_core(up, 6, 1, 1, uout, 9) != -1) return 18;
    if (kernel_rt_codec_decode_core(up, 6, 2, 0, NULL, -1) != -1) return 19;
    if (kernel_rt_codec_decode_core(up, 6, 2, 2, NULL, -1) != 2) return 20;
    cases += 8;

    printf("%ld\n", cases);
    return 0;
}
"""


def check_borrowed(f, params):
    if "w" in params and (params.count("w") != 1 or not params.endswith("wi")):
        raise ValueError("expected one byte output pointer followed by capacity")
    stores = {node.targets[0] for node in ast.walk(f)
              if isinstance(node, ast.Assign) and len(node.targets) == 1}
    pointers = {a.arg: t for a, t in zip(f.args.args, params) if t in "pw"}
    for node in ast.walk(f):
        if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name):
            mode = pointers.get(node.value.id)
            if mode == "w":
                assert node in stores and not isinstance(node.slice, ast.Slice)
            else:
                assert isinstance(node.ctx, ast.Load)
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.Name) and child.id in pointers:
                assert isinstance(node, ast.Subscript) and node.value is child


def check_contract():
    rows = {}
    seen = {}
    for _, (_, _, publics) in KERNELS.items():
        for public, sig in publics:
            assert rs.runtime_entry(public).signature == sig, (public, sig)
            if public in seen:
                assert seen[public] == sig
                continue
            seen[public] = sig
            rows[public] = (sig[0], sig[1:])
    signatures.check_signatures(ROOT, rows)
    funcs = ast.parse(SOURCE.read_text(encoding="ascii")).body
    assert [getattr(f, "name", None) for f in funcs] == list(KERNELS)
    types = {"i": "int", "p": "ptr[u8]", "w": "ptr[u8]"}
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
            ("kernel_rt_codec_is_ascii", "pa_bytes_decode"),
            ("kernel_rt_codec_is_ascii", "pa_bytes_decode_ex"),
            ("kernel_rt_codec_is_ascii", "pa_str_encode_ex"),
            ("kernel_rt_codec_enc_id", "pa_bytes_decode_ex"),
            ("kernel_rt_codec_enc_id", "pa_str_encode_ex"),
            ("kernel_rt_codec_latin1_to_utf8", "pa_bytes_decode_ex"),
            ("kernel_rt_codec_decode_core", "pa_bytes_decode"),
            ("kernel_rt_codec_decode_core", "pa_bytes_decode_ex"),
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
