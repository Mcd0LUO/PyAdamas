"""Standalone verification for dict_set_extra runtime pilot package."""
import ast
from pathlib import Path
import re
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bootstrap"))
import runtime_selfhost as rs  # noqa: E402
import runtime_signatures as signatures  # noqa: E402

MODULE = "dict_set_extra"
SOURCE = ROOT / "runtime/selfhost/dict_set_extra.py"
BRIDGE = ROOT / "bootstrap/runtime_selfhost_dict_set_extra.c"
ORACLE = ROOT / "bootstrap/runtime_selfhost_dict_set_extra.py"

STR_PUBLICS = (
    ("pa_dict_get_str", "ipi"),
    ("pa_dict_contains_str", "ipi"),
    ("pa_dict_try_get_str", "ipip"),
    ("pa_dict_get_or_str", "ipii"),
    ("pa_dict_get_opt_str", "ipi"),
    ("pa_dict_set_str", "vpii"),
    ("pa_dict_bump_str", "vpiii"),
    ("pa_strmap_get", "ipi"),
    ("pa_strmap_get_or", "ipii"),
    ("pa_strmap_contains", "ipi"),
    ("pa_strmap_set", "vpii"),
    ("pa_strmap_bump", "vpiii"),
    ("pa_set_eq", "ipp"),
    ("pa_set_cmp", "ippi"),
)
KERNELS = {
    "rt_dict_probe_tag": ("i", "xiui", STR_PUBLICS),
    "rt_dict_str_eq": ("i", "ppi", STR_PUBLICS),
    "rt_hash_f64_core": ("i", "u", (("pa_hash_f64", "if"),)),
    "rt_dict_order_walk": ("i", "qiiixi", (
        ("pa_dict_key_at", "ipi"),
        ("pa_dict_val_at", "ipi"),
    )),
}
FALLBACKS = (
    "pa_dict_get_str",
    "pa_dict_contains_str",
    "pa_dict_try_get_str",
    "pa_dict_get_or_str",
    "pa_dict_get_opt_str",
    "pa_dict_set_str",
    "pa_dict_bump_str",
    "pa_strmap_get",
    "pa_strmap_get_or",
    "pa_strmap_contains",
    "pa_strmap_set",
    "pa_strmap_bump",
    "pa_hash_f64",
    "pa_dict_key_at",
    "pa_dict_val_at",
    "pa_set_eq",
    "pa_set_cmp",
)
UNCATALOGED = {
    "pa_dict_get_str": "ipi",
    "pa_dict_contains_str": "ipi",
    "pa_dict_get_or_str": "ipii",
    "pa_dict_get_opt_str": "ipi",
    "pa_dict_set_str": "vpii",
    "pa_dict_bump_str": "vpiii",
    "pa_dict_val_at": "ipi",
}
POINTER_KERNELS = {"rt_dict_probe_tag", "rt_dict_str_eq", "rt_dict_order_walk"}

PROBE_C = r"""
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>

extern int64_t kernel_rt_dict_probe_tag(uint32_t*, int64_t, uint64_t, int64_t);
extern int64_t kernel_rt_dict_str_eq(const uint8_t*, const uint8_t*, int64_t);
extern int64_t kernel_rt_hash_f64_core(uint64_t);
extern int64_t kernel_rt_dict_order_walk(const int64_t*, int64_t, int64_t, int64_t,
                                         uint32_t*, int64_t);

extern void* pa_dict_new(int64_t, int64_t, int64_t, int64_t, int64_t);
extern void* str_new(const char*, int64_t);
extern void pa_dict_set_str(void*, int64_t, int64_t);
extern int64_t pa_dict_get_str(void*, int64_t);
extern int64_t pa_dict_contains_str(void*, int64_t);
extern int64_t pa_dict_try_get_str(void*, int64_t, int64_t*);
extern int64_t pa_dict_get_or_str(void*, int64_t, int64_t);
extern int64_t pa_dict_get_opt_str(void*, int64_t);
extern void pa_dict_bump_str(void*, int64_t, int64_t, int64_t);
extern void pa_strmap_set(void*, int64_t, int64_t);
extern void pa_strmap_bump(void*, int64_t, int64_t, int64_t);
extern int64_t pa_strmap_get(void*, int64_t);
extern int64_t pa_strmap_get_or(void*, int64_t, int64_t);
extern int64_t pa_strmap_contains(void*, int64_t);
extern int64_t pa_hash_f64(double);
extern int64_t pa_dict_key_at(void*, int64_t);
extern int64_t pa_dict_val_at(void*, int64_t);
extern void pa_dict_set(void*, int64_t, int64_t);
extern int64_t pa_set_eq(void*, void*);
extern int64_t pa_set_cmp(void*, void*, int64_t);
extern void pa_dict_remove(void*, int64_t, int64_t);
extern void pa_rc_inc(void*);

static uint64_t ref_mix64(uint64_t x) {
    x ^= x >> 30;
    x *= 0xbf58476d1ce4e5b9ull;
    x ^= x >> 27;
    x *= 0x94d049bb133111ebull;
    x ^= x >> 31;
    return x;
}

static int64_t ref_hash_f64(double d) {
    if (d == 0.0) return 1;
    if (isfinite(d) && d >= -9223372036854775808.0 && d < 9223372036854775808.0) {
        int64_t iv = (int64_t)d;
        if ((double)iv == d) {
            int64_t h = (int64_t)ref_mix64((uint64_t)iv);
            return h ? h : 1;
        }
    }
    uint64_t bits = 0;
    memcpy(&bits, &d, sizeof bits);
    int64_t h = (int64_t)ref_mix64(bits);
    return h ? h : 1;
}

int main(void) {
    long page = sysconf(_SC_PAGESIZE);
    if (page <= 0) return 1;
    uint8_t* mem = mmap(NULL, 9 * page, PROT_NONE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (mem == MAP_FAILED) return 1;
    uint8_t* idx_p = mem + page;
    uint8_t* s1_p = mem + 3 * page;
    uint8_t* s2_p = mem + 5 * page;
    uint8_t* ord_p = mem + 7 * page;
    if (mprotect(idx_p, page, PROT_READ | PROT_WRITE) ||
        mprotect(s1_p, page, PROT_READ | PROT_WRITE) ||
        mprotect(s2_p, page, PROT_READ | PROT_WRITE) ||
        mprotect(ord_p, page, PROT_READ | PROT_WRITE)) return 2;

    long cases = 0;
    uint32_t* idx = (uint32_t*)(idx_p + page - 8 * 4);
    memset(idx, 0, 8 * 4);
    uint64_t hv = 0xab00000000000001ull;
    idx[1] = 0xFFFFFFFFu;
    idx[2] = (uint32_t)((0x12u << 24) | 1u);
    idx[3] = (uint32_t)((0xabu << 24) | 2u);
    if (mprotect(idx_p, page, PROT_READ)) return 2;
    if (kernel_rt_dict_probe_tag(idx, 8, hv, 1) != 3) return 3;
    if (kernel_rt_dict_probe_tag(idx, 8, hv, 4) != -1) return 4;
    if (kernel_rt_dict_probe_tag(idx, 7, hv, 0) != -1) return 5;
    cases += 3;

    const char* txt = "long_key_name_for_guard_page_check";
    size_t n = strlen(txt);
    uint8_t* a = s1_p + page - n;
    uint8_t* b = s2_p + page - n;
    memcpy(a, txt, n);
    memcpy(b, txt, n);
    if (mprotect(s1_p, page, PROT_READ) || mprotect(s2_p, page, PROT_READ)) return 2;
    if (kernel_rt_dict_str_eq(a, b, (int64_t)n) != 1) return 6;
    if (kernel_rt_dict_str_eq(a + 1, b, (int64_t)n - 1) != 0) return 7;
    if (kernel_rt_dict_str_eq(a, b, 0) != 1) return 8;
    if (kernel_rt_dict_str_eq(a, b, -1) != 0) return 9;
    cases += 4;

    /* Walk 3 entries linked 2 -> 0 -> 1 -> -1. */
    int64_t raw_ent[12] = {
        1, 10, 100, ((int64_t)1 << 32) | 2,
        2, 20, 200, ((int64_t)0xFFFFFFFFu << 32) | 0,
        3, 30, 300, ((int64_t)0 << 32) | 0xFFFFFFFFu,
    };
    uint32_t* out = (uint32_t*)(ord_p + page - 3 * 4);
    int64_t got_n = kernel_rt_dict_order_walk(raw_ent, 2, 3, 3, out, 3);
    if (got_n != 3 || out[0] != 2 || out[1] != 0 || out[2] != 1) return 10;
    if (kernel_rt_dict_order_walk(raw_ent, 2, 3, 3, out, 2) != -1) return 11;
    if (kernel_rt_dict_order_walk(raw_ent, 2, 2, 3, out, 3) != -2) return 12;
    cases += 3;

    double ftests[] = {0.0, -0.0, 1.0, -1.0, 3.5, 1e20, -9223372036854775808.0,
                       9223372036854775808.0, INFINITY, -INFINITY, NAN};
    for (size_t i = 0; i < sizeof(ftests) / sizeof(ftests[0]); ++i) {
        if (pa_hash_f64(ftests[i]) != ref_hash_f64(ftests[i])) return 20 + (int)i;
        ++cases;
    }

    /* Wrapper checks for str dicts, strmap, order rebuild, and set comparisons. */
    void* d = pa_dict_new(1, 1, 0, -1, -1);
    void* k1 = str_new("long_alpha_key", 14);
    void* k2 = str_new("long_beta_key!", 14);
    void* kmiss = str_new("long_missing_k", 14);
    pa_rc_inc(k1); pa_dict_set_str(d, (int64_t)(uintptr_t)k1, 10);
    pa_rc_inc(k1); pa_dict_set_str(d, (int64_t)(uintptr_t)k1, 20);
    pa_rc_inc(k2); pa_dict_set_str(d, (int64_t)(uintptr_t)k2, 30);
    pa_dict_bump_str(d, (int64_t)(uintptr_t)k1, 0, 5);
    int64_t tv = 0;
    if (pa_dict_get_str(d, (int64_t)(uintptr_t)k1) != 25) return 40;
    if (pa_dict_contains_str(d, (int64_t)(uintptr_t)k2) != 1) return 41;
    if (pa_dict_contains_str(d, (int64_t)(uintptr_t)kmiss) != 0) return 42;
    if (pa_dict_try_get_str(d, (int64_t)(uintptr_t)k2, &tv) != 1 || tv != 30) return 43;
    if (pa_dict_get_or_str(d, (int64_t)(uintptr_t)kmiss, 77) != 77) return 44;
    if (pa_dict_get_opt_str(d, (int64_t)(uintptr_t)kmiss) != 0) return 45;
    pa_dict_remove(d, (int64_t)(uintptr_t)k1, 0);
    if (pa_dict_key_at(d, 0) != (int64_t)(uintptr_t)k2) return 46;
    if (pa_dict_val_at(d, 0) != 30) return 47;
    cases += 8;

    /* Promote a dense str->int dict (>= 64 entries) to exercise strmap wrappers. */
    void* sm = pa_dict_new(1, 1, 0, -1, -1);
    char buf[32];
    void* keep = NULL;
    for (int i = 0; i < 70; ++i) {
        int m = snprintf(buf, sizeof buf, "strmap_long_key_%03d", i);
        void* ks = str_new(buf, m);
        if (i == 42) { pa_rc_inc(ks); keep = ks; }
        pa_strmap_set(sm, (int64_t)(uintptr_t)ks, i);
    }
    pa_rc_inc(keep);
    pa_strmap_set(sm, (int64_t)(uintptr_t)keep, 420);
    pa_strmap_bump(sm, (int64_t)(uintptr_t)keep, 0, 8);
    if (pa_strmap_contains(sm, (int64_t)(uintptr_t)keep) != 1) return 50;
    if (pa_strmap_get(sm, (int64_t)(uintptr_t)keep) != 428) return 51;
    if (pa_strmap_get_or(sm, (int64_t)(uintptr_t)kmiss, -9) != -9) return 52;
    cases += 3;

    void* sa = pa_dict_new(0, 0, 0, -1, -1);
    void* sb = pa_dict_new(0, 0, 0, -1, -1);
    pa_dict_set(sa, -5, 0); pa_dict_set(sa, 10, 0);
    pa_dict_set(sb, -5, 0); pa_dict_set(sb, 10, 0); pa_dict_set(sb, 20, 0);
    if (pa_set_eq(sa, sb) != 0) return 53;
    if (pa_set_cmp(sa, sb, 0) != 1 || pa_set_cmp(sa, sb, 1) != 1) return 54;
    if (pa_set_cmp(sb, sa, 2) != 1 || pa_set_cmp(sb, sa, 3) != 1) return 55;
    cases += 3;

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
                if name in POINTER_KERNELS:
                    rs.POINTER_KERNELS.add(name)
                    rs.CALL_GUARDS[name] = {"pa_raise"}
                else:
                    rs.CALL_GUARDS.pop(name, None)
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
            ("kernel_rt_dict_probe_tag", "pa_dict_get_str"),
            ("kernel_rt_dict_probe_tag", "pa_dict_contains_str"),
            ("kernel_rt_dict_probe_tag", "pa_dict_try_get_str"),
            ("kernel_rt_dict_probe_tag", "pa_dict_get_or_str"),
            ("kernel_rt_dict_probe_tag", "pa_dict_get_opt_str"),
            ("kernel_rt_dict_probe_tag", "pa_dict_set_str"),
            ("kernel_rt_dict_probe_tag", "pa_dict_bump_str"),
            ("kernel_rt_dict_probe_tag", "pa_strmap_get"),
            ("kernel_rt_dict_probe_tag", "pa_strmap_get_or"),
            ("kernel_rt_dict_probe_tag", "pa_strmap_contains"),
            ("kernel_rt_dict_probe_tag", "pa_strmap_set"),
            ("kernel_rt_dict_probe_tag", "pa_strmap_bump"),
            ("kernel_rt_hash_f64_core", "pa_hash_f64"),
            ("kernel_rt_dict_order_walk", "pa_dict_key_at"),
            ("kernel_rt_dict_order_walk", "pa_dict_val_at"),
            ("kernel_rt_dict_probe_tag", "pa_set_eq"),
            ("kernel_rt_dict_probe_tag", "pa_set_cmp"),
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
