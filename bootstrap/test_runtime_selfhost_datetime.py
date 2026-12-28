"""Standalone verification for P2-04 datetime runtime pilot package."""
import ast
from pathlib import Path
import re
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bootstrap"))
import runtime_selfhost as rs  # noqa: E402
import runtime_signatures as signatures  # noqa: E402

MODULE = "datetime"
SOURCE = ROOT / "runtime/selfhost/datetime.py"
BRIDGE = ROOT / "bootstrap/runtime_selfhost_datetime.c"
ORACLE = ROOT / "bootstrap/runtime_selfhost_datetime.py"

KERNELS = {
    "rt_dt_validate": ("i", "qi", (
        ("pa_date_new", "piii"),
        ("pa_datetime_new", "piiiiii"),
        ("pa_datetime_new_fields", "pp"),
        ("pa_datetime_replace", "ppp"),
        ("pa_datetime_add_delta", "pppi"),
    )),
    "rt_dt_weekday": ("i", "iii", (("pa_datetime_field", "ipi"),)),
    "rt_words_cmp": ("i", "qqi", (("pa_datetime_cmp", "ipp"), ("pa_timedelta_cmp", "ipp"))),
    "rt_dt_diff": ("i", "qqoi", (("pa_datetime_diff", "ppp"),)),
    "rt_dt_add_delta": ("i", "qqiioi", (("pa_datetime_add_delta", "pppi"),)),
    "rt_td_normalize": ("i", "iiioi", (
        ("pa_timedelta_new", "piii"),
        ("pa_timedelta_add", "ppp"),
        ("pa_timedelta_sub", "ppp"),
        ("pa_timedelta_mul", "ppi"),
        ("pa_timedelta_neg", "pp"),
    )),
    "rt_td_total_seconds": ("f", "iii", (("pa_timedelta_total_seconds", "fp"),)),
}
FALLBACKS = (
    "pa_date_new",
    "pa_datetime_new",
    "pa_datetime_new_fields",
    "pa_datetime_field",
    "pa_datetime_cmp",
    "pa_datetime_diff",
    "pa_datetime_add_delta",
    "pa_datetime_replace",
    "pa_timedelta_new",
    "pa_timedelta_cmp",
    "pa_timedelta_add",
    "pa_timedelta_sub",
    "pa_timedelta_mul",
    "pa_timedelta_neg",
    "pa_timedelta_total_seconds",
)
POINTER_KERNELS = {k for k, (_, args, _) in KERNELS.items() if any(c in args for c in "pqogmw")}
EXTRA_GUARDS = {
    "rt_dt_diff": {"pa_panic_div0", "pa_panic_overflow"},
}

PROBE_C = r"""
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

extern int64_t kernel_rt_dt_validate(const int64_t*, int64_t);
extern int64_t kernel_rt_dt_weekday(int64_t, int64_t, int64_t);
extern int64_t kernel_rt_words_cmp(const int64_t*, const int64_t*, int64_t);
extern int64_t kernel_rt_dt_diff(const int64_t*, const int64_t*, int64_t*, int64_t);
extern int64_t kernel_rt_dt_add_delta(const int64_t*, const int64_t*, int64_t, int64_t, int64_t*, int64_t);
extern int64_t kernel_rt_td_normalize(int64_t, int64_t, int64_t, int64_t*, int64_t);
extern double kernel_rt_td_total_seconds(int64_t, int64_t, int64_t);

int main(void) {
    long cases = 0;
    int64_t ok[7] = {2000, 2, 29, 23, 59, 59, 999999};
    int64_t bad_leap[7] = {1900, 2, 29, 0, 0, 0, 0};
    int64_t bad_yr[7] = {0, 1, 1, 0, 0, 0, 0};
    int64_t bad_mo[7] = {2024, 13, 1, 0, 0, 0, 0};
    int64_t bad_hr[7] = {2024, 1, 1, 24, 0, 0, 0};
    int64_t bad_mi[7] = {2024, 1, 1, 0, 60, 0, 0};
    int64_t bad_sc[7] = {2024, 1, 1, 0, 0, 60, 0};
    int64_t bad_us[7] = {2024, 1, 1, 0, 0, 0, 1000000};
    if (kernel_rt_dt_validate(ok, 6) != -1) return 1;
    if (kernel_rt_dt_validate(ok, 7) != 0) return 2;
    if (kernel_rt_dt_validate(bad_yr, 7) != 1) return 3;
    if (kernel_rt_dt_validate(bad_mo, 7) != 2) return 4;
    if (kernel_rt_dt_validate(bad_leap, 7) != 3) return 5;
    if (kernel_rt_dt_validate(bad_hr, 7) != 4) return 6;
    if (kernel_rt_dt_validate(bad_mi, 7) != 5) return 7;
    if (kernel_rt_dt_validate(bad_sc, 7) != 6) return 8;
    if (kernel_rt_dt_validate(bad_us, 7) != 7) return 9;
    cases += 9;

    /* 1970-01-01 was Thursday (3); 0001-01-01 was Monday (0); 9999-12-31 was Friday (4). */
    if (kernel_rt_dt_weekday(1, 1, 1) != 0) return 10;
    if (kernel_rt_dt_weekday(1970, 1, 1) != 3) return 11;
    if (kernel_rt_dt_weekday(2000, 2, 29) != 1) return 12;
    if (kernel_rt_dt_weekday(9999, 12, 31) != 4) return 13;
    cases += 4;

    /* Compare and diff extremes. */
    int64_t dmin[7] = {1, 1, 1, 0, 0, 0, 0};
    int64_t dmax[7] = {9999, 12, 31, 23, 59, 59, 999999};
    if (kernel_rt_words_cmp(dmin, dmax, 7) != -1) return 14;
    if (kernel_rt_words_cmp(dmax, dmin, 7) != 1) return 15;
    if (kernel_rt_words_cmp(dmin, dmin, 7) != 0) return 16;
    int64_t diff[3];
    if (kernel_rt_dt_diff(dmax, dmin, diff, 2) != -1) return 17;
    if (kernel_rt_dt_diff(dmax, dmin, diff, 3) != 3) return 18;
    if (diff[0] != 3652058 || diff[1] != 86399 || diff[2] != 999999) return 19;
    if (kernel_rt_dt_diff(dmin, dmax, diff, 3) != 3) return 20;
    if (diff[0] != -3652059 || diff[1] != 0 || diff[2] != 1) return 21;
    cases += 5;

    /* add_delta carry, borrow, INT64_MIN, and range overflow checks. */
    int64_t out[7];
    int64_t one_us[3] = {0, 0, 1};
    int64_t huge_neg[3] = {INT64_MIN, 0, 0};
    int64_t huge_pos[3] = {INT64_MAX, 0, 0};
    if (kernel_rt_dt_add_delta(dmax, one_us, 0, 0, out, 6) != -1) return 22;
    if (kernel_rt_dt_add_delta(dmax, one_us, 0, 0, out, 7) != -2) return 23;
    if (kernel_rt_dt_add_delta(dmin, one_us, 1, 0, out, 7) != -2) return 24;
    if (kernel_rt_dt_add_delta(dmin, huge_neg, 1, 0, out, 7) != -2) return 25;
    if (kernel_rt_dt_add_delta(dmax, huge_pos, 0, 0, out, 7) != -2) return 26;
    if (kernel_rt_dt_add_delta(dmax, one_us, 0, 1, out, 7) != 7 ||
        out[0] != 9999 || out[1] != 12 || out[2] != 31 || out[3] != 0) return 27;
    if (kernel_rt_dt_add_delta(ok, one_us, 0, 0, out, 7) != 7 ||
        out[0] != 2000 || out[1] != 3 || out[2] != 1 || out[3] != 0 ||
        out[4] != 0 || out[5] != 0 || out[6] != 0) return 28;
    cases += 7;

    /* td_normalize negatives and carries. */
    int64_t norm[3];
    if (kernel_rt_td_normalize(0, 0, -1, norm, 2) != -1) return 29;
    if (kernel_rt_td_normalize(0, 0, -1, norm, 3) != 3) return 30;
    if (norm[0] != -1 || norm[1] != 86399 || norm[2] != 999999) return 31;
    if (kernel_rt_td_normalize(1, 90061, 1500000, norm, 3) != 3) return 32;
    if (norm[0] != 2 || norm[1] != 3662 || norm[2] != 500000) return 33;
    cases += 3;

    /* total_seconds exact and large-magnitude rounding. */
    if (kernel_rt_td_total_seconds(-1, 86399, 999999) != -1e-6) return 34;
    if (kernel_rt_td_total_seconds(0, 0, 0) != 0.0) return 35;
    double big_neg = kernel_rt_td_total_seconds(-104250, 123, 456789);
    double want_neg = (double)(-104250LL * 86400LL + 123 + 1) + (double)(456789 - 1000000) / 1000000.0;
    if (memcmp(&big_neg, &want_neg, sizeof(double))) return 36;
    cases += 3;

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
                        ("kernel_rt_dt_validate", "dt_make_checked"),
                        ("dt_make_checked", "pa_date_new"),
                        ("dt_make_checked", "pa_datetime_new"),
                        ("dt_make_checked", "pa_datetime_new_fields"),
                        ("dt_make_checked", "pa_datetime_replace"),
                        ("dt_make_checked", "pa_datetime_add_delta"),
                        ("kernel_rt_dt_weekday", "pa_datetime_field"),
                        ("kernel_rt_words_cmp", "pa_datetime_cmp"),
                        ("kernel_rt_words_cmp", "pa_timedelta_cmp"),
                        ("kernel_rt_dt_diff", "pa_datetime_diff"),
                        ("kernel_rt_dt_add_delta", "pa_datetime_add_delta"),
                        ("kernel_rt_td_normalize", "td_make_norm"),
                        ("td_make_norm", "pa_timedelta_new"),
                        ("td_make_norm", "pa_timedelta_add"),
                        ("td_make_norm", "pa_timedelta_sub"),
                        ("td_make_norm", "pa_timedelta_mul"),
                        ("td_make_norm", "pa_timedelta_neg"),
                        ("kernel_rt_td_total_seconds", "pa_timedelta_total_seconds"),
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

        print(f"PASS {MODULE}: probe_cases={probe_cases} oracle_lines={len(want.splitlines())} "
              f"bridge_imports={bridge_imports}")


if __name__ == "__main__":
    build_and_verify()
