"""Standalone verification for P2-05 random runtime pilot package."""
import ast
from pathlib import Path
import re
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bootstrap"))
import runtime_selfhost as rs  # noqa: E402
import runtime_signatures as signatures  # noqa: E402

MODULE = "random"
SOURCE = ROOT / "runtime/selfhost/random.py"
BRIDGE = ROOT / "bootstrap/runtime_selfhost_random.c"
ORACLE = ROOT / "bootstrap/runtime_selfhost_random.py"

KERNELS = {
    "rt_mt_seed_i64": ("i", "xi", (
        ("pa_random_new_i64", "pi"),
        ("pa_random_new_auto", "p"),
        ("pa_random_seed_i64", "vpi"),
        ("pa_random_seed_auto", "vp"),
        ("pa_random_new", "pi"),
        ("pa_random_seed", "vpi"),
        ("pa_random_gseed_i64", "vi"),
        ("pa_random_gseed_auto", "v"),
        ("pa_random_gseed", "vi"),
    )),
    "rt_mt_next_double": ("f", "xioi", (
        ("pa_random_next", "fp"),
        ("pa_random_uniform", "fpff"),
        ("pa_random_gnext", "f"),
        ("pa_random_guniform", "fff"),
        ("pa_random_gnormalvariate", "fff"),
        ("pa_random_ggammavariate", "fff"),
        ("pa_random_gbetavariate", "fff"),
        ("pa_random_glognormvariate", "fff"),
        ("pa_random_gparetovariate", "ff"),
        ("pa_random_gweibullvariate", "fff"),
        ("pa_random_gauss", "fpff"),
        ("pa_random_expovariate", "fpf"),
        ("pa_random_triangular", "fpfff"),
        ("pa_random_choices", "pppi"),
    )),
    "rt_mt_getrandbits": ("u", "xiioi", (
        ("pa_random_getrandbits", "ipi"),
        ("pa_random_randbytes", "pi"),
    )),
    "rt_mt_randbelow": ("u", "xiuoi", (
        ("pa_random_randint", "ipii"),
        ("pa_random_randrange", "ipiii"),
        ("pa_random_choice", "ipp"),
        ("pa_random_grandint", "iii"),
        ("pa_random_gchoice", "ip"),
        ("pa_random_sample", "pppi"),
    )),
    "rt_mt_shuffle": ("i", "mixioi", (
        ("pa_random_shuffle", "vpp"),
        ("pa_random_gshuffle", "vp"),
    )),
    "rt_uniform_from": ("f", "fff", (("pa_random_uniform", "fpff"), ("pa_random_guniform", "fff"))),
}
FALLBACKS = (
    "pa_random_new_i64",
    "pa_random_new_auto",
    "pa_random_seed_i64",
    "pa_random_seed_auto",
    "pa_random_new",
    "pa_random_seed",
    "pa_random_next",
    "pa_random_getrandbits",
    "pa_random_randint",
    "pa_random_randrange",
    "pa_random_choice",
    "pa_random_shuffle",
    "pa_random_uniform",
    "pa_random_gseed_i64",
    "pa_random_gseed_auto",
    "pa_random_gseed",
    "pa_random_gnext",
    "pa_random_grandint",
    "pa_random_gchoice",
    "pa_random_guniform",
    "pa_random_gshuffle",
    "pa_random_randbytes",
    "pa_random_gnormalvariate",
    "pa_random_ggammavariate",
    "pa_random_gbetavariate",
    "pa_random_glognormvariate",
    "pa_random_gparetovariate",
    "pa_random_gweibullvariate",
    "pa_random_gauss",
    "pa_random_expovariate",
    "pa_random_triangular",
    "pa_random_sample",
    "pa_random_choices",
)
UNCATALOGED = {
    "pa_random_new_i64": "pi",
    "pa_random_new_auto": "p",
    "pa_random_seed_i64": "vpi",
    "pa_random_seed_auto": "vp",
    "pa_random_new": "pi",
    "pa_random_seed": "vpi",
    "pa_random_next": "fp",
    "pa_random_getrandbits": "ipi",
    "pa_random_randint": "ipii",
    "pa_random_randrange": "ipiii",
    "pa_random_choice": "ipp",
    "pa_random_shuffle": "vpp",
    "pa_random_uniform": "fpff",
    "pa_random_gseed_i64": "vi",
    "pa_random_gseed_auto": "v",
    "pa_random_gseed": "vi",
    "pa_random_gnext": "f",
    "pa_random_grandint": "iii",
    "pa_random_gchoice": "ip",
    "pa_random_guniform": "fff",
    "pa_random_gshuffle": "vp",
    "pa_random_randbytes": "pi",
    "pa_random_gnormalvariate": "fff",
    "pa_random_ggammavariate": "fff",
    "pa_random_gbetavariate": "fff",
    "pa_random_glognormvariate": "fff",
    "pa_random_gparetovariate": "ff",
    "pa_random_gweibullvariate": "fff",
    "pa_random_gauss": "fpff",
    "pa_random_expovariate": "fpf",
    "pa_random_triangular": "fpfff",
    "pa_random_sample": "pppi",
    "pa_random_choices": "pppi",
}
POINTER_KERNELS = {k for k, (_, args, _) in KERNELS.items() if any(c in args for c in "pqwomgsxr")}
EXTRA_GUARDS = {
    "rt_mt_getrandbits": {"pa_panic_div0", "pa_panic_overflow"},
    "rt_mt_randbelow": {"pa_panic_div0", "pa_panic_overflow"},
    "rt_mt_shuffle": {"pa_panic_div0", "pa_panic_overflow"},
}

PROBE_C = r"""
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>

#define MT_N 624
#define MT_M 397
#define MT_MATRIX_A 0x9908b0dfU
#define MT_UPPER_MASK 0x80000000U
#define MT_LOWER_MASK 0x7fffffffU

typedef struct {
    uint32_t mt[MT_N];
    int64_t index;
} RefRng;

static void ref_init_genrand(RefRng* r, uint32_t s) {
    r->mt[0] = s;
    for (uint32_t i = 1; i < MT_N; ++i)
        r->mt[i] = 1812433253U * (r->mt[i - 1] ^ (r->mt[i - 1] >> 30)) + i;
    r->index = MT_N;
}

static void ref_seed_i64(RefRng* r, int64_t seed) {
    uint64_t n = seed < 0 ? (uint64_t)(-(seed + 1)) + 1 : (uint64_t)seed;
    uint32_t key[2];
    int64_t kn = 0;
    if (n == 0) { key[0] = 0; kn = 1; }
    else { while (n && kn < 2) { key[kn++] = (uint32_t)(n & 0xffffffffU); n >>= 32; } }
    ref_init_genrand(r, 19650218U);
    int64_t i = 1, j = 0, k = MT_N > kn ? MT_N : kn;
    for (; k; k--) {
        r->mt[i] = (r->mt[i] ^ ((r->mt[i - 1] ^ (r->mt[i - 1] >> 30)) * 1664525U)) + key[j] + (uint32_t)j;
        i++; j++;
        if (i >= MT_N) { r->mt[0] = r->mt[MT_N - 1]; i = 1; }
        if (j >= kn) j = 0;
    }
    for (k = MT_N - 1; k; k--) {
        r->mt[i] = (r->mt[i] ^ ((r->mt[i - 1] ^ (r->mt[i - 1] >> 30)) * 1566083941U)) - (uint32_t)i;
        i++;
        if (i >= MT_N) { r->mt[0] = r->mt[MT_N - 1]; i = 1; }
    }
    r->mt[0] = 0x80000000U;
}

static uint32_t ref_next32(RefRng* r) {
    static const uint32_t mag01[2] = {0U, MT_MATRIX_A};
    uint32_t y;
    if (r->index >= MT_N) {
        int64_t kk;
        for (kk = 0; kk < MT_N - MT_M; ++kk) {
            y = (r->mt[kk] & MT_UPPER_MASK) | (r->mt[kk + 1] & MT_LOWER_MASK);
            r->mt[kk] = r->mt[kk + MT_M] ^ (y >> 1) ^ mag01[y & 1U];
        }
        for (; kk < MT_N - 1; ++kk) {
            y = (r->mt[kk] & MT_UPPER_MASK) | (r->mt[kk + 1] & MT_LOWER_MASK);
            r->mt[kk] = r->mt[kk + (MT_M - MT_N)] ^ (y >> 1) ^ mag01[y & 1U];
        }
        y = (r->mt[MT_N - 1] & MT_UPPER_MASK) | (r->mt[0] & MT_LOWER_MASK);
        r->mt[MT_N - 1] = r->mt[MT_M - 1] ^ (y >> 1) ^ mag01[y & 1U];
        r->index = 0;
    }
    y = r->mt[r->index++];
    y ^= y >> 11;
    y ^= (y << 7) & 0x9d2c5680U;
    y ^= (y << 15) & 0xefc60000U;
    y ^= y >> 18;
    return y;
}

static double ref_next_double(RefRng* r) {
    uint32_t a = ref_next32(r) >> 5;
    uint32_t b = ref_next32(r) >> 6;
    return ((double)a * 67108864.0 + (double)b) * (1.0 / 9007199254740992.0);
}

static uint64_t ref_getrandbits(RefRng* r, int64_t k) {
    if (k <= 0) return 0;
    if (k <= 32) return (uint64_t)(ref_next32(r) >> (32 - k));
    uint64_t res = 0;
    int64_t left = k, shift = 0;
    while (left > 0) {
        uint32_t rv = ref_next32(r);
        if (left < 32) rv >>= (32 - left);
        if (shift < 64) res |= (uint64_t)rv << shift;
        shift += 32;
        left -= 32;
    }
    return res;
}

static uint64_t ref_randbelow(RefRng* r, uint64_t n) {
    if (n == 0) return 0;
    int64_t k = 0;
    for (uint64_t t = n; t; t >>= 1) k++;
    uint64_t v = ref_getrandbits(r, k);
    while (v >= n) v = ref_getrandbits(r, k);
    return v;
}

extern int64_t kernel_rt_mt_seed_i64(uint32_t*, int64_t);
extern double kernel_rt_mt_next_double(uint32_t*, int64_t, int64_t*, int64_t);
extern uint64_t kernel_rt_mt_getrandbits(uint32_t*, int64_t, int64_t, int64_t*, int64_t);
extern uint64_t kernel_rt_mt_randbelow(uint32_t*, int64_t, uint64_t, int64_t*, int64_t);
extern int64_t kernel_rt_mt_shuffle(int64_t*, int64_t, uint32_t*, int64_t, int64_t*, int64_t);
extern double kernel_rt_uniform_from(double, double, double);
extern void* pa_random_new_i64(int64_t);
extern int64_t pa_random_getrandbits(void*, int64_t);
extern int64_t pa_random_randrange(void*, int64_t, int64_t, int64_t);

int main(void) {
    long page = sysconf(_SC_PAGESIZE);
    if (page <= 0 || page < MT_N * 4) return 1;
    uint8_t* mem = mmap(NULL, 5 * page, PROT_NONE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (mem == MAP_FAILED) return 1;
    uint8_t* state_page = mem + page;
    uint8_t* out_page = mem + 3 * page;
    if (mprotect(state_page, page, PROT_READ | PROT_WRITE) ||
        mprotect(out_page, page, PROT_READ | PROT_WRITE)) return 2;
    /* Place MT state flush against the upper guard page. */
    uint32_t* st = (uint32_t*)(state_page + page - MT_N * 4);
    int64_t* oi = (int64_t*)(out_page + page - 8);
    RefRng ref;
    long cases = 0;
    int64_t seeds[] = {0, 1, -1, 42, INT64_MAX, INT64_MIN, 0x123456789abcdef0LL};
    for (size_t s = 0; s < sizeof(seeds) / sizeof(seeds[0]); ++s) {
        ref_seed_i64(&ref, seeds[s]);
        int64_t idx = kernel_rt_mt_seed_i64(st, seeds[s]);
        if (idx != MT_N || memcmp(st, ref.mt, MT_N * 4)) return 10 + (int)s;
        for (int i = 0; i < 630; ++i) {
            double got = kernel_rt_mt_next_double(st, idx, oi, 1);
            double want = ref_next_double(&ref);
            if (memcmp(&got, &want, sizeof(double)) || *oi != ref.index) return 20;
            idx = *oi;
            ++cases;
        }
        int bits[] = {0, 1, 32, 33, 64, 65, 100};
        for (size_t b = 0; b < sizeof(bits) / sizeof(bits[0]); ++b) {
            uint64_t got = kernel_rt_mt_getrandbits(st, idx, bits[b], oi, 1);
            uint64_t want = ref_getrandbits(&ref, bits[b]);
            if (got != want || *oi != ref.index) return 30 + (int)b;
            idx = *oi;
            ++cases;
        }
        uint64_t bounds[] = {0, 1, 2, 7, 1000, (1ULL << 32) + 5, (1ULL << 63) + 123};
        for (size_t n = 0; n < sizeof(bounds) / sizeof(bounds[0]); ++n) {
            uint64_t got = kernel_rt_mt_randbelow(st, idx, bounds[n], oi, 1);
            uint64_t want = ref_randbelow(&ref, bounds[n]);
            if (got != want || *oi != ref.index) return 40 + (int)n;
            idx = *oi;
            ++cases;
        }
        int64_t a[12], b[12];
        for (int i = 0; i < 12; ++i) { a[i] = i * 3; b[i] = i * 3; }
        for (int i = 11; i > 0; --i) {
            uint64_t j = ref_randbelow(&ref, (uint64_t)(i + 1));
            int64_t t = b[i]; b[i] = b[j]; b[j] = t;
        }
        if (kernel_rt_mt_shuffle(a, 12, st, idx, oi, 1) != 12 ||
            *oi != ref.index || memcmp(a, b, sizeof(a))) return 50;
        idx = *oi;
        if (kernel_rt_mt_next_double(st, idx, oi, 0) != -1.0) return 51;
        if (kernel_rt_mt_getrandbits(st, idx, 8, oi, 0) != 0) return 52;
        if (kernel_rt_mt_randbelow(st, idx, 8, oi, 0) != 0) return 53;
        if (kernel_rt_mt_shuffle(a, 12, st, idx, oi, 0) != -1) return 54;
        double u = kernel_rt_uniform_from(-2.5, 7.5, 0.25);
        double uw = -2.5 + (7.5 - (-2.5)) * 0.25;
        if (memcmp(&u, &uw, sizeof(double))) return 55;
        cases += 6;
    }
    /* Exercise pa_random_getrandbits and pa_random_randrange wrappers directly. */
    void* wr = pa_random_new_i64(99);
    ref_seed_i64(&ref, 99);
    if (pa_random_getrandbits(wr, 0) != 0) return 56;
    if (pa_random_getrandbits(wr, 1) != (int64_t)(ref_getrandbits(&ref, 1) & 0x7fffffffffffffffULL)) return 57;
    if (pa_random_getrandbits(wr, 33) != (int64_t)(ref_getrandbits(&ref, 33) & 0x7fffffffffffffffULL)) return 58;
    if (pa_random_getrandbits(wr, 65) != (int64_t)(ref_getrandbits(&ref, 65) & 0x7fffffffffffffffULL)) return 59;
    int64_t rr_pos = 0 + 3 * (int64_t)ref_randbelow(&ref, 17);
    if (pa_random_randrange(wr, 0, 50, 3) != rr_pos) return 60;
    int64_t rr_neg = 50 + (-3) * (int64_t)ref_randbelow(&ref, 17);
    if (pa_random_randrange(wr, 50, 0, -3) != rr_neg) return 61;
    cases += 6;
    printf("%ld\n", cases);
    return 0;
}
"""


def check_borrowed(f, params):
    if "o" in params and (params.count("o") != 1 or not params.endswith("oi")):
        raise ValueError("expected one word output pointer followed by capacity")
    if "m" in params and params.count("m") != 1:
        raise ValueError("expected one read-write word pointer")
    if "x" in params and params.count("x") != 1:
        raise ValueError("expected one read-write u32 pointer")
    stores = {node.targets[0] for node in ast.walk(f)
              if isinstance(node, ast.Assign) and len(node.targets) == 1}
    pointers = {a.arg: t for a, t in zip(f.args.args, params) if t in "pqwomgxrs"}
    writes = 0
    for node in ast.walk(f):
        if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name):
            mode = pointers.get(node.value.id)
            if mode == "o":
                assert node in stores and not isinstance(node.slice, ast.Slice)
                writes += 1
            elif mode in ("m", "x", "r"):
                assert not isinstance(node.slice, ast.Slice) and isinstance(node.ctx, (ast.Load, ast.Store))
            else:
                assert isinstance(node.ctx, ast.Load)
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.Name) and child.id in pointers:
                assert isinstance(node, ast.Subscript) and node.value is child
    if "o" in params:
        assert writes > 0


def check_contract():
    rows = {}
    for _, (_, _, publics) in KERNELS.items():
        for public, sig in publics:
            assert UNCATALOGED[public] == sig
            # pa_random_seed shares a declaration line in rt_api_stdlib.h so header regex skips it.
            if public != "pa_random_seed":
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
    allowed_calls = {"pa_recursion_guard"} | ({"pa_raise"} if name in POINTER_KERNELS else set()) | EXTRA_GUARDS.get(name, set())
    for call in re.findall(r"^\s*callq?\s+([^\s]+)", body, re.MULTILINE):
        assert call in allowed_calls, f"not a leaf: {symbol} calls {call}"
    files = [ln for ln in text.splitlines() if ln.startswith("\t.file ")]
    data = ""
    if name in POINTER_KERNELS:
        section = '\t.section .data.rel.ro,"aw",@progbits\n'
        assert text.startswith(section) and section in text[len(section):]
        data = section + text[len(section):].partition(section)[0]
        masks = re.findall(r"([.]Lscanmask[0-9]+)\(%rip\)", body)
        assert len(masks) <= 1, f"unexpected scanmask count for {name}: {masks}"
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
                rs.CALL_GUARDS[name] = (
                    ({"pa_raise"} if name in POINTER_KERNELS else set())
                    | EXTRA_GUARDS.get(name, set())
                )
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
                    need = {
                        ("kernel_rt_mt_seed_i64", "seed_obj"),
                        ("seed_obj", "pa_random_new_i64"),
                        ("seed_obj", "pa_random_seed_i64"),
                        ("seed_obj", "pa_random_seed"),
                        ("seed_obj", "pa_random_new"),
                        ("seed_obj", "pa_random_gseed_i64"),
                        ("next_double_obj", "pa_random_next"),
                        ("next_double_obj", "pa_random_uniform"),
                        ("kernel_rt_uniform_from", "pa_random_uniform"),
                        ("randbelow_obj", "pa_random_randint"),
                        ("randbelow_obj", "pa_random_choice"),
                        ("kernel_rt_mt_shuffle", "pa_random_shuffle"),
                        ("kernel_rt_mt_next_double", "next_double_obj"),
                        ("kernel_rt_mt_randbelow", "randbelow_obj"),
                    }
                    origin = ""
                    for ln in code.splitlines():
                        if ln.endswith(">:"):
                            origin = ln.partition("<")[2][:-2]
                        elif "call" in ln:
                            m = re.search(r"\bcallq?\s+[0-9a-f]+ <(\w+)>", ln)
                            if m:
                                need.discard((m[1], origin))
                    assert not need, f"missing wrapper->kernel calls: {need}"

        # Verify pa_random_getrandbits and pa_random_randrange bindings inside linked probe_exe.
        pcode = rs.run("objdump", "-d", probe_exe)
        origin = ""
        found_grb = False
        found_rr = False
        for ln in pcode.splitlines():
            if ln.endswith(">:"):
                origin = ln.partition("<")[2][:-2]
            elif origin == "pa_random_getrandbits" and "kernel_rt_mt_getrandbits" in ln:
                found_grb = True
            elif origin == "pa_random_randrange" and "randbelow_obj" in ln:
                found_rr = True
        assert found_grb and found_rr, (found_grb, found_rr)

        # Differential check for exact error messages matching rt_random.c.
        diff_src = work / "diff_rng.py"
        diff_src.write_text(
            'import random\n'
            'r = random.Random(1)\n'
            'try:\n    print(r.randint(5, 3))\n'
            'except ValueError as e:\n    print(str(e))\n'
            'empty: list[int] = []\n'
            'try:\n    print(r.choice(empty))\n'
            'except IndexError as e:\n    print(str(e))\n',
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
