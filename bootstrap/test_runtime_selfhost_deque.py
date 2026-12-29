"""Standalone verification for deque runtime pilot package."""
import ast
from pathlib import Path
import re
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bootstrap"))
import runtime_selfhost as rs  # noqa: E402
import runtime_signatures as signatures  # noqa: E402

MODULE = "deque"
SOURCE = ROOT / "runtime/selfhost/deque.py"
BRIDGE = ROOT / "bootstrap/runtime_selfhost_deque.c"
ORACLE = ROOT / "bootstrap/runtime_selfhost_deque.py"

KERNELS = {
    "rt_dq_grow_copy": ("i", "qiiioi", (
        ("pa_deque_append", "vpi"),
        ("pa_deque_appendleft", "vpi"),
        ("pa_deque_to_list", "pp"),
        ("pa_deque_copy", "pp"),
    )),
    "rt_dq_rotate_step": ("i", "miiii", (("pa_deque_rotate", "vpi"),)),
    "rt_dq_reverse": ("i", "miii", (("pa_deque_reverse", "vp"),)),
    "rt_dq_shift_insert": ("i", "miiiii", (("pa_deque_insert", "vpii"),)),
    "rt_dq_shift_remove": ("i", "miiii", (("pa_deque_remove", "vpii"),)),
}
FALLBACKS = (
    "pa_deque_append",
    "pa_deque_appendleft",
    "pa_deque_rotate",
    "pa_deque_reverse",
    "pa_deque_insert",
    "pa_deque_remove",
    "pa_deque_to_list",
    "pa_deque_copy",
)
UNCATALOGED = {
    "pa_deque_append": "vpi",
    "pa_deque_appendleft": "vpi",
    "pa_deque_rotate": "vpi",
    "pa_deque_reverse": "vp",
    "pa_deque_insert": "vpii",
    "pa_deque_remove": "vpii",
    "pa_deque_to_list": "pp",
    "pa_deque_copy": "pp",
}
POINTER_KERNELS = set(KERNELS)
EXTRA_GUARDS = {
    "rt_dq_rotate_step": {"pa_panic_div0", "pa_panic_overflow"},
}

PROBE_C = r"""
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>

extern int64_t kernel_rt_dq_grow_copy(const int64_t*, int64_t, int64_t, int64_t, int64_t*, int64_t);
extern int64_t kernel_rt_dq_rotate_step(int64_t*, int64_t, int64_t, int64_t, int64_t);
extern int64_t kernel_rt_dq_reverse(int64_t*, int64_t, int64_t, int64_t);
extern int64_t kernel_rt_dq_shift_insert(int64_t*, int64_t, int64_t, int64_t, int64_t, int64_t);
extern int64_t kernel_rt_dq_shift_remove(int64_t*, int64_t, int64_t, int64_t, int64_t);

int main(void) {
    long page = sysconf(_SC_PAGESIZE);
    if (page <= 0) return 1;
    uint8_t* mem = mmap(NULL, 5 * page, PROT_NONE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (mem == MAP_FAILED) return 1;
    uint8_t* rw = mem + page;
    uint8_t* ow = mem + 3 * page;
    if (mprotect(rw, page, PROT_READ | PROT_WRITE) ||
        mprotect(ow, page, PROT_READ | PROT_WRITE)) return 2;

    long cases = 0;
    int64_t* ring = (int64_t*)(rw + page - 8 * 8);
    for (int i = 0; i < 8; ++i) ring[i] = 0;
    /* Logical [10, 20, 30, 40, 50] wrapped starting at head=6, cap=8. */
    ring[6] = 10; ring[7] = 20; ring[0] = 30; ring[1] = 40; ring[2] = 50;
    int64_t* out = (int64_t*)(ow + page - 5 * 8);
    if (kernel_rt_dq_grow_copy(ring, 6, 8, 5, out, 5) != 5) return 3;
    int64_t exp0[5] = {10, 20, 30, 40, 50};
    if (memcmp(out, exp0, sizeof(exp0))) return 4;
    if (kernel_rt_dq_grow_copy(ring, 6, 8, 5, out, 4) != -1) return 5;
    cases += 2;

    int64_t head = kernel_rt_dq_rotate_step(ring, 8, 6, 5, 2);
    if (kernel_rt_dq_grow_copy(ring, head, 8, 5, out, 5) != 5) return 6;
    int64_t exp1[5] = {40, 50, 10, 20, 30};
    if (memcmp(out, exp1, sizeof(exp1))) return 7;
    head = kernel_rt_dq_rotate_step(ring, 8, head, 5, -3);
    if (kernel_rt_dq_grow_copy(ring, head, 8, 5, out, 5) != 5) return 8;
    int64_t exp2[5] = {20, 30, 40, 50, 10};
    if (memcmp(out, exp2, sizeof(exp2))) return 9;
    cases += 2;

    if (kernel_rt_dq_reverse(ring, 8, head, 5) != 5) return 10;
    if (kernel_rt_dq_grow_copy(ring, head, 8, 5, out, 5) != 5) return 11;
    int64_t exp3[5] = {10, 50, 40, 30, 20};
    if (memcmp(out, exp3, sizeof(exp3))) return 12;
    cases += 1;

    if (kernel_rt_dq_shift_insert(ring, 8, head, 5, 2, 99) != 6) return 13;
    if (kernel_rt_dq_shift_remove(ring, 8, head, 6, 4) != 5) return 14;
    if (kernel_rt_dq_grow_copy(ring, head, 8, 5, out, 5) != 5) return 15;
    int64_t exp4[5] = {10, 50, 99, 40, 20};
    if (memcmp(out, exp4, sizeof(exp4))) return 16;
    cases += 2;

    /* Full-ring O(1) rotation check. */
    int64_t full[4] = {1, 2, 3, 4};
    if (kernel_rt_dq_rotate_step(full, 4, 0, 4, 1) != 3) return 17;
    if (kernel_rt_dq_shift_insert(full, 4, 0, 4, 0, 9) != -1) return 18;
    if (kernel_rt_dq_shift_remove(full, 4, 0, 0, 0) != -1) return 19;
    cases += 3;

    printf("%ld\n", cases);
    return 0;
}
"""


def check_borrowed(f, params):
    if "o" in params and (params.count("o") != 1 or not params.endswith("oi")):
        raise ValueError("expected one word output pointer followed by capacity")
    if "m" in params and params.count("m") != 1:
        raise ValueError("expected one read-write word pointer")
    stores = {node.targets[0] for node in ast.walk(f)
              if isinstance(node, ast.Assign) and len(node.targets) == 1}
    pointers = {a.arg: t for a, t in zip(f.args.args, params) if t in "pqom"}
    for node in ast.walk(f):
        if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name):
            mode = pointers.get(node.value.id)
            if mode == "o":
                assert node in stores and not isinstance(node.slice, ast.Slice)
            elif mode == "m":
                assert not isinstance(node.slice, ast.Slice) and isinstance(node.ctx, (ast.Load, ast.Store))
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
            assert UNCATALOGED[public] == sig, (public, sig)
            if public in seen:
                assert seen[public] == sig
                continue
            seen[public] = sig
            rows[public] = (sig[0], sig[1:])
    signatures.check_signatures(ROOT, rows)
    funcs = ast.parse(SOURCE.read_text(encoding="ascii")).body
    assert [getattr(f, "name", None) for f in funcs] == list(KERNELS)
    types = {"i": "int", "q": "ptr[int]", "o": "ptr[int]", "m": "ptr[int]"}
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
            ("kernel_rt_dq_grow_copy", "pa_deque_append"),
            ("kernel_rt_dq_grow_copy", "pa_deque_appendleft"),
            ("kernel_rt_dq_grow_copy", "pa_deque_to_list"),
            ("kernel_rt_dq_grow_copy", "pa_deque_copy"),
            ("kernel_rt_dq_rotate_step", "pa_deque_rotate"),
            ("kernel_rt_dq_reverse", "pa_deque_reverse"),
            ("kernel_rt_dq_shift_insert", "pa_deque_insert"),
            ("kernel_rt_dq_shift_remove", "pa_deque_remove"),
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
