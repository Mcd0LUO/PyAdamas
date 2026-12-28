"""Standalone verification for class_dyn runtime pilot package."""
import ast
from pathlib import Path
import re
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bootstrap"))
import runtime_selfhost as rs  # noqa: E402
import runtime_signatures as signatures  # noqa: E402

MODULE = "class_dyn"
SOURCE = ROOT / "runtime/selfhost/class_dyn.py"
BRIDGE = ROOT / "bootstrap/runtime_selfhost_class_dyn.c"
ORACLE = ROOT / "bootstrap/runtime_selfhost_class_dyn.py"

KERNELS = {
    "rt_qualname_tail": ("i", "pi", (
        ("pa_class_name", "pp"),
        ("pa_class_name_any", "pi"),
        ("pa_class_repr", "pp"),
        ("pa_instance_type_name", "pi"),
        ("pa_instance_default_str", "pp"),
    )),
    "rt_own_has_slot": ("i", "qi", (("pa_super_lookup", "pppip"),)),
    "rt_bytes_eq_dyn": ("i", "ppi", (
        ("pa_is_named_class", "ipp"),
        ("pa_super_lookup", "pppip"),
    )),
    "rt_dyn_cache_slot": ("i", "qi", (
        ("pa_dyn_slot_cached", "ippp"),
        ("pa_dyn_fn_cached", "pppp"),
    )),
    "rt_dyn_check_small_ints": ("i", "qi", (("pa_dyn_check", "vpii"),)),
    "rt_dyn_dict_small_ints": ("i", "qi", (("pa_dyn_check_dict", "vpiiii"),)),
}
FALLBACKS = (
    "pa_class_name",
    "pa_class_name_any",
    "pa_class_repr",
    "pa_instance_type_name",
    "pa_instance_default_str",
    "pa_is_named_class",
    "pa_super_lookup",
    "pa_dyn_slot_cached",
    "pa_dyn_fn_cached",
    "pa_dyn_check",
    "pa_dyn_check_dict",
)
UNCATALOGED = {
    "pa_class_name": "pp",
    "pa_instance_type_name": "pi",
    "pa_instance_default_str": "pp",
    "pa_super_lookup": "pppip",
    "pa_dyn_slot_cached": "ippp",
    "pa_dyn_fn_cached": "pppp",
}
POINTER_KERNELS = set(KERNELS)

PROBE_C = r"""
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>

extern int64_t kernel_rt_qualname_tail(const uint8_t*, int64_t);
extern int64_t kernel_rt_own_has_slot(const int64_t*, int64_t);
extern int64_t kernel_rt_bytes_eq_dyn(const uint8_t*, const uint8_t*, int64_t);
extern int64_t kernel_rt_dyn_cache_slot(const int64_t*, int64_t);
extern int64_t kernel_rt_dyn_check_small_ints(const int64_t*, int64_t);
extern int64_t kernel_rt_dyn_dict_small_ints(const int64_t*, int64_t);

extern void* pa_class_new(int64_t, int64_t, int64_t*, void*);
extern void* pa_class_name(void*);
extern void* pa_class_repr(void*);
extern void* str_new(const char*, int64_t);
extern void pa_dyn_check(void*, int64_t, int64_t);
extern void* pa_list_new(int64_t, int64_t);
extern void pa_list_append(void*, int64_t, int64_t);
extern int64_t pa_dyn_slot_cached(int64_t*, int64_t*, const char*);
extern void* pa_dyn_fn_cached(int64_t*, int64_t*, const char*);
extern int64_t pa_is_named_class(void*, void*);
extern void* pa_super_lookup(void*, void*, int64_t, void*);
extern void* pa_obj_new(int64_t, void (*)(void*), void (*)(void*));
extern void* pa_instance_type_name(int64_t);
extern void* pa_instance_default_str(void*);
extern void pa_dyn_check_dict(void*, int64_t, int64_t, int64_t, int64_t);
extern void* pa_dict_new(int64_t, int64_t, int64_t, int64_t, int64_t);
extern void pa_dict_set(void*, int64_t, int64_t);

typedef struct { int64_t pub, len, chash; const char* data; } S;
static int64_t dummy_fn(void* self) { (void)self; return 77; }

int main(void) {
    long page = sysconf(_SC_PAGESIZE);
    if (page <= 0) return 1;
    uint8_t* mem = mmap(NULL, 7 * page, PROT_NONE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (mem == MAP_FAILED) return 1;
    uint8_t* p1 = mem + page;
    uint8_t* p2 = mem + 3 * page;
    uint8_t* q1 = mem + 5 * page;
    if (mprotect(p1, page, PROT_READ | PROT_WRITE) ||
        mprotect(p2, page, PROT_READ | PROT_WRITE) ||
        mprotect(q1, page, PROT_READ | PROT_WRITE)) return 2;

    long cases = 0;
    const char* qn = "pkg.sub.Widget";
    size_t qn_len = strlen(qn);
    uint8_t* s1 = p1 + page - qn_len;
    uint8_t* s2 = p2 + page - qn_len;
    memcpy(s1, qn, qn_len);
    memcpy(s2, qn, qn_len);
    if (mprotect(p1, page, PROT_READ) || mprotect(p2, page, PROT_READ)) return 2;

    if (kernel_rt_qualname_tail(s1, (int64_t)qn_len) != 8) return 3;
    if (kernel_rt_qualname_tail(s1 + 8, 6) != 0) return 4;
    if (kernel_rt_qualname_tail(s1, 0) != 0) return 5;
    if (kernel_rt_bytes_eq_dyn(s1, s2, (int64_t)qn_len) != 1) return 6;
    if (kernel_rt_bytes_eq_dyn(s1, s2, -1) != 0) return 7;
    cases += 5;

    /* Word arrays ending at a guard page boundary. */
    int64_t raw_own[4] = {3, 2, 5, 9};
    int64_t raw_cache[2] = {1234, 7};
    int64_t raw_ints[3] = {0, 42, 65535};
    int64_t raw_bad[2] = {1, 65536};
    int64_t raw_ents[8] = {1, 10, 20, 0, 2, 30, 65535, 0};
    int64_t* ents = (int64_t*)(q1 + page - sizeof(raw_ents));
    int64_t* bad = ents - 2;
    int64_t* ints = bad - 3;
    int64_t* cache = ints - 2;
    int64_t* own = cache - 4;
    memcpy(ents, raw_ents, sizeof(raw_ents));
    memcpy(bad, raw_bad, sizeof(raw_bad));
    memcpy(ints, raw_ints, sizeof(raw_ints));
    memcpy(cache, raw_cache, sizeof(raw_cache));
    memcpy(own, raw_own, sizeof(raw_own));
    if (mprotect(q1, page, PROT_READ)) return 2;

    if (kernel_rt_own_has_slot(own, 5) != 1) return 8;
    if (kernel_rt_own_has_slot(own, 4) != 0) return 9;
    if (kernel_rt_dyn_cache_slot(cache, 1234) != 7) return 10;
    if (kernel_rt_dyn_cache_slot(cache, 999) != -1) return 11;
    if (kernel_rt_dyn_cache_slot(cache, 0) != -1) return 12;
    if (kernel_rt_dyn_check_small_ints(ints, 3) != 1) return 13;
    if (kernel_rt_dyn_check_small_ints(bad, 2) != 0) return 14;
    if (kernel_rt_dyn_dict_small_ints(ents, 2) != 1) return 15;
    cases += 8;

    /* Wrapper checks for class metadata, super lookup, inline cache, and guards. */
    int64_t base_own[2] = {1, 0};
    int64_t child_own[1] = {0};
    int64_t base_blk[11];
    int64_t child_blk[11];
    memset(base_blk, 0, sizeof(base_blk));
    memset(child_blk, 0, sizeof(child_blk));
    int64_t mro[3] = {2, (int64_t)(uintptr_t)child_blk, (int64_t)(uintptr_t)base_blk};
    base_blk[0] = (int64_t)(uintptr_t)mro;
    base_blk[1] = 1;
    base_blk[2] = (int64_t)(uintptr_t)(base_blk + 10);
    base_blk[3] = (int64_t)(uintptr_t)base_own;
    base_blk[4] = (int64_t)(uintptr_t)"mod.Base";
    base_blk[7] = 1001;
    base_blk[10] = (int64_t)(uintptr_t)dummy_fn;
    child_blk[0] = (int64_t)(uintptr_t)mro;
    child_blk[1] = 2;
    child_blk[2] = (int64_t)(uintptr_t)(child_blk + 10);
    child_blk[3] = (int64_t)(uintptr_t)child_own;
    child_blk[4] = (int64_t)(uintptr_t)"mod.Child";
    child_blk[7] = 1002;
    child_blk[10] = (int64_t)(uintptr_t)dummy_fn;

    int64_t* child_vt = child_blk + 10;
    void* inst = pa_obj_new(8, NULL, NULL);
    *(int64_t**)inst = child_vt;
    S* cname = (S*)str_new("mod.Child", 9);
    S* mname = (S*)str_new("f", 1);
    void* cls = pa_class_new(2, 0, child_vt, cname);
    S* short_nm = (S*)pa_class_name(cls);
    S* repr_nm = (S*)pa_class_repr(cls);
    S* type_nm = (S*)pa_instance_type_name((int64_t)(uintptr_t)inst);
    S* def_nm = (S*)pa_instance_default_str(inst);
    if (short_nm->len != 5 || memcmp(short_nm->data, "Child", 5)) return 16;
    if (repr_nm->len != 15 || memcmp(repr_nm->data, "<class 'Child'>", 15)) return 17;
    if (type_nm->len != 5 || memcmp(type_nm->data, "Child", 5)) return 18;
    if (def_nm->len != 14 || memcmp(def_nm->data, "<Child object>", 14)) return 19;
    if (pa_is_named_class(inst, cname) != 1) return 20;
    if (pa_super_lookup(inst, cname, 0, mname) != (void*)(uintptr_t)dummy_fn) return 21;
    int64_t site_cache[2] = {1002, 0};
    if (pa_dyn_slot_cached(site_cache, child_vt, "f") != 0) return 22;
    if (pa_dyn_fn_cached(site_cache, child_vt, "f") != (void*)(uintptr_t)dummy_fn) return 23;
    cases += 8;

    void* lst = pa_list_new(3, 2);
    pa_list_append(lst, 1, 2);
    pa_list_append(lst, 42, 2);
    pa_dyn_check(lst, 5, 2);
    void* dct = pa_dict_new(3, 2, 2, -1, -1);
    pa_dict_set(dct, 7, 99);
    pa_dyn_check_dict(dct, 5, 2, 5, 2);
    cases += 2;

    printf("%ld\n", cases);
    return 0;
}
"""


def check_contract():
    rows = {}
    seen = {}
    for _, (_, _, publics) in KERNELS.items():
        for public, sig in publics:
            expected = UNCATALOGED.get(public)
            if expected is None:
                expected = rs.runtime_entry(public).signature
            assert expected == sig, (public, expected, sig)
            if public in seen:
                assert seen[public] == sig
                continue
            seen[public] = sig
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
            ("kernel_rt_qualname_tail", "pa_class_name"),
            ("kernel_rt_qualname_tail", "pa_class_repr"),
            ("kernel_rt_qualname_tail", "pa_instance_type_name"),
            ("kernel_rt_qualname_tail", "pa_instance_default_str"),
            ("kernel_rt_bytes_eq_dyn", "pa_is_named_class"),
            ("kernel_rt_bytes_eq_dyn", "pa_super_lookup"),
            ("kernel_rt_own_has_slot", "pa_super_lookup"),
            ("kernel_rt_dyn_cache_slot", "pa_dyn_slot_cached"),
            ("kernel_rt_dyn_cache_slot", "pa_dyn_fn_cached"),
            ("kernel_rt_dyn_check_small_ints", "pa_dyn_check"),
            ("kernel_rt_dyn_dict_small_ints", "pa_dyn_check_dict"),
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
