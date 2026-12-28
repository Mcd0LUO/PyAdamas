"""Standalone verification for P2-01 stdlib_bytes runtime pilot package."""
from pathlib import Path
import re
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bootstrap"))
import runtime_selfhost as rs  # noqa: E402
import runtime_signatures as signatures  # noqa: E402

MODULE = "stdlib_bytes"
SOURCE = ROOT / "runtime/selfhost/stdlib_bytes.py"
BRIDGE = ROOT / "bootstrap/runtime_selfhost_stdlib_bytes.c"
ORACLE = ROOT / "bootstrap/runtime_selfhost_stdlib_bytes.py"

KERNELS = {
    "rt_repeat_bytes": ("i", "piiwi", (("pa_str_repeat", "ppi"), ("pa_bytes_repeat", "ppi"))),
    "rt_b64encode": ("i", "piiwi", (("pa_b64encode", "ppi"),)),
    "rt_b64decode": ("i", "piwi", (("pa_b64decode", "pp"),)),
    "rt_bytes_fromhex": ("i", "piwi", (("pa_bytes_fromhex", "pp"),)),
    "rt_int_from_bytes": ("u", "pii", (("pa_int_from_bytes", "ipi"),)),
    "rt_int_to_bytes": ("i", "uiiwi", (("pa_int_to_bytes", "piii"),)),
}
FALLBACKS = (
    "pa_str_repeat",
    "pa_bytes_repeat",
    "pa_b64encode",
    "pa_b64decode",
    "pa_bytes_fromhex",
    "pa_int_from_bytes",
    "pa_int_to_bytes",
)
POINTER_KERNELS = set(KERNELS)
EXTRA_GUARDS = {
    "rt_repeat_bytes": {"pa_panic_div0", "pa_panic_overflow"},
}

PROBE_C = r"""
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>

typedef const uint8_t* Bytes;
extern int64_t kernel_rt_repeat_bytes(Bytes, int64_t, int64_t, uint8_t*, int64_t);
extern int64_t kernel_rt_b64encode(Bytes, int64_t, int64_t, uint8_t*, int64_t);
extern int64_t kernel_rt_b64decode(Bytes, int64_t, uint8_t*, int64_t);
extern int64_t kernel_rt_bytes_fromhex(Bytes, int64_t, uint8_t*, int64_t);
extern uint64_t kernel_rt_int_from_bytes(Bytes, int64_t, int64_t);
extern int64_t kernel_rt_int_to_bytes(uint64_t, int64_t, int64_t, uint8_t*, int64_t);

static int b64val(unsigned char c) {
    if (c >= 'A' && c <= 'Z') return c - 'A';
    if (c >= 'a' && c <= 'z') return c - 'a' + 26;
    if (c >= '0' && c <= '9') return c - '0' + 52;
    if (c == '+' || c == '-') return 62;
    if (c == '/' || c == '_') return 63;
    return -1;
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
    for (long i = 0; i < page; ++i) input[i] = (uint8_t)(131 * i + 17);
    if (mprotect(input, page, PROT_READ)) return 2;

    long cases = 0;
    /* repeat_bytes guard-page, measure, and short-capacity checks. */
    for (int edge = 0; edge < 4; ++edge) {
        for (int64_t len = 0; len <= 33; ++len) {
            for (int64_t cnt = 0; cnt <= 5; ++cnt) {
                int64_t total = len * cnt;
                Bytes src = input + ((edge & 1) ? page - len : 0);
                uint8_t* dst = output + ((edge & 2) ? page - total : 0);
                if (kernel_rt_repeat_bytes(src, len, cnt, NULL, -1) != total) return 3;
                if (kernel_rt_repeat_bytes(src, len, cnt, dst, total) != total) return 4;
                for (int64_t r = 0; r < cnt; ++r)
                    if (len && memcmp(dst + r * len, src, (size_t)len)) return 5;
                if (total && kernel_rt_repeat_bytes(src, len, cnt, dst, total - 1) != -1) return 6;
                ++cases;
            }
        }
    }
    if (kernel_rt_repeat_bytes(input, -1, 2, output, page) != -1) return 7;
    if (kernel_rt_repeat_bytes(input, 2, -1, output, page) != -1) return 8;
    if (kernel_rt_repeat_bytes(input, 1000000000000LL, 1000000000LL, NULL, -1) != -1) return 9;
    if (kernel_rt_repeat_bytes(input, 1000000000000LL, 1000000000LL, output, 64) != -1) return 10;

    /* b64encode and b64decode round-trips across page edges and short capacities. */
    static const char std_tab[] = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    static const char url_tab[] = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_";
    uint8_t* round = malloc((size_t)page);
    if (!round) return 11;
    for (int edge = 0; edge < 4; ++edge) {
        for (int64_t n = 0; n <= 128; ++n) {
            int64_t need = (n / 3) * 4 + (n % 3 ? 4 : 0);
            Bytes src = input + ((edge & 1) ? page - n : 0);
            uint8_t* dst = output + ((edge & 2) ? page - need : 0);
            for (int urlsafe = 0; urlsafe < 2; ++urlsafe) {
                const char* tab = urlsafe ? url_tab : std_tab;
                if (kernel_rt_b64encode(src, n, urlsafe, NULL, -1) != need) return 12;
                if (kernel_rt_b64encode(src, n, urlsafe, dst, need) != need) return 13;
                if (need && kernel_rt_b64encode(src, n, urlsafe, dst, need - 1) != -1) return 14;
                for (int64_t i = 0; i < n; i += 3) {
                    int rem = (int)(n - i);
                    uint32_t v = ((uint32_t)src[i] << 16) |
                                 (rem > 1 ? ((uint32_t)src[i + 1] << 8) : 0) |
                                 (rem > 2 ? (uint32_t)src[i + 2] : 0);
                    int64_t oi = (i / 3) * 4;
                    if (dst[oi] != tab[(v >> 18) & 63] ||
                        dst[oi + 1] != tab[(v >> 12) & 63] ||
                        dst[oi + 2] != (rem > 1 ? tab[(v >> 6) & 63] : '=') ||
                        dst[oi + 3] != (rem > 2 ? tab[v & 63] : '=')) return 15;
                }
                if (kernel_rt_b64decode(dst, need, NULL, -1) != n) return 16;
                if (kernel_rt_b64decode(dst, need, round, n) != n) return 17;
                if (n && memcmp(round, src, (size_t)n)) return 18;
                if (n && kernel_rt_b64decode(dst, need, round, n - 1) != -1) return 19;
                ++cases;
            }
        }
    }
    if (kernel_rt_b64decode((Bytes)"A", 1, output, page) != -2) return 20;
    if (kernel_rt_b64decode((Bytes)"AAAAA", 5, output, page) != -2) return 21;
    if (kernel_rt_b64decode((Bytes)"Zm9vYmFyX", 9, NULL, -1) != -2) return 22;
    /* Verify non-alphabet skipping matches reference b64val logic. */
    static const uint8_t noisy[] = "Z m\t9\nv!Y@m#F$y=";
    if (kernel_rt_b64decode(noisy, (int64_t)sizeof(noisy) - 1, output, page) != 6 ||
        memcmp(output, "foobar", 6)) return 23;
    (void)b64val;

    /* bytes_fromhex guard-page, measure, short-capacity, and invalid inputs. */
    static const uint8_t hex_in[] = "00 0f F0\t12\n34\r56 78 9a bc de fF";
    static const uint8_t hex_want[] = {0x00, 0x0f, 0xf0, 0x12, 0x34, 0x56, 0x78, 0x9a, 0xbc, 0xde, 0xff};
    int64_t hlen = (int64_t)sizeof(hex_in) - 1;
    if (mprotect(input, page, PROT_READ | PROT_WRITE)) return 24;
    memcpy(input + page - hlen, hex_in, (size_t)hlen);
    if (mprotect(input, page, PROT_READ)) return 24;
    uint8_t* hdst = output + page - (int64_t)sizeof(hex_want);
    if (kernel_rt_bytes_fromhex(input + page - hlen, hlen, NULL, -1) != (int64_t)sizeof(hex_want)) return 25;
    if (kernel_rt_bytes_fromhex(input + page - hlen, hlen, hdst, (int64_t)sizeof(hex_want)) != (int64_t)sizeof(hex_want)) return 26;
    if (memcmp(hdst, hex_want, sizeof(hex_want))) return 27;
    if (kernel_rt_bytes_fromhex(input + page - hlen, hlen, hdst, (int64_t)sizeof(hex_want) - 1) != -1) return 28;
    if (kernel_rt_bytes_fromhex((Bytes)"0", 1, output, page) != -2) return 29;
    if (kernel_rt_bytes_fromhex((Bytes)"0g", 2, output, page) != -2) return 30;
    if (kernel_rt_bytes_fromhex((Bytes)"0123", 4, NULL, -1) != 2) return 31;

    /* int_from_bytes and int_to_bytes including truncation (>8 bytes) and guard pages. */
    for (int edge = 0; edge < 2; ++edge) {
        for (int64_t n = 0; n <= 16; ++n) {
            Bytes src = input + (edge ? page - n : 0);
            for (int little = 0; little < 2; ++little) {
                uint64_t want = 0;
                int64_t lim = n > 8 ? 8 : n;
                for (int64_t i = 0; i < lim; ++i) {
                    int64_t sh = little ? (8 * i) : (8 * (lim - 1 - i));
                    want |= (uint64_t)src[i] << (uint64_t)sh;
                }
                if (kernel_rt_int_from_bytes(src, n, little) != want) return 32;
                uint8_t* dst = output + (edge ? page - n : 0);
                if (kernel_rt_int_to_bytes(want, n, little, NULL, -1) != n) return 33;
                if (kernel_rt_int_to_bytes(want, n, little, dst, n) != n) return 34;
                if (n && kernel_rt_int_to_bytes(want, n, little, dst, n - 1) != -1) return 35;
                if (n <= 8 && n && memcmp(dst, src, (size_t)n)) return 36;
                if (n > 8) {
                    for (int64_t i = 8; i < n; ++i) {
                        int64_t pos = little ? i : (n - 1 - i);
                        if (dst[pos] != 0) return 37;
                    }
                }
                ++cases;
            }
        }
    }
    if (kernel_rt_int_to_bytes(0, -1, 0, output, page) != -2) return 38;
    free(round);
    printf("%ld\n", cases);
    return 0;
}
"""


def check_contract():
    rows = {}
    for _, (_, _, publics) in KERNELS.items():
        for public, sig in publics:
            assert rs.runtime_entry(public).signature == sig, (public, sig)
            rows[public] = (sig[0], sig[1:])
    signatures.check_signatures(ROOT, rows)
    import ast
    text = SOURCE.read_text(encoding="ascii")
    funcs = ast.parse(text).body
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
                       data=rs.leaf_assembly(text, sym, name))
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

        # Verify every wrapper disassembles with a call to its kernel.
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

        print(f"PASS {MODULE}: probe_cases={probe_cases} oracle_lines={len(want.splitlines())} "
              f"bridge_imports={bridge_imports}")


if __name__ == "__main__":
    build_and_verify()
