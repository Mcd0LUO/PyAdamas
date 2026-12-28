"""Opt-in Linux x86-64 runtime pilot. Never replace the default rt.o."""
import ast
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import random
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "bootstrap"))
import runtime_signatures as signatures  # noqa: E402
from src.shared.runtime_abi import runtime_entry  # noqa: E402

SOURCE = ROOT / "runtime/selfhost/int_bits.py"
NATIVE = ROOT / "build/native"
COMPILER = NATIVE / "pyadamas"
REFERENCE = NATIVE / "rt.o"
OUT = ROOT / "build/runtime-selfhost"
KERNELS = {
    "rt_bit_length": "pa_int_bit_length",
    "rt_bit_count": "pa_int_bit_count",
    "rt_abs": "pa_abs_i64",
    "rt_pow": "pa_pow_i64",
    "rt_gcd": "pa_math_gcd",
    "rt_lcm": "pa_math_lcm",
}
GUARD = {"pa_stack_floor", "pa_recursion_guard"}
DIV_GUARDS = {"rt_gcd": {"pa_panic_div0"},
              "rt_lcm": {"pa_panic_div0", "pa_panic_overflow"}}


def run(*args, data=None, runtime=REFERENCE):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYADAMAS_", "BOOTSTRAP_"))}
    env.update(LC_ALL="C", PYADAMAS_RT_O=str(runtime), PYADAMAS_NO_PROGCACHE="1")
    return subprocess.run(args, cwd=ROOT, env=env, text=True, input=data,
                          stdout=subprocess.PIPE, check=True, timeout=60).stdout


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check_contract():
    # The math imports use MOD_FUNCS, not the logical call.rt catalog.
    native = ast.parse((ROOT / "src/lower/native.py").read_text())
    imports = next(ast.literal_eval(n.value) for n in native.body if isinstance(n, ast.AnnAssign)
                   and isinstance(n.target, ast.Name) and n.target.id == "MOD_FUNCS")
    rows = {}
    for public in KERNELS.values():
        sig = runtime_entry(public).signature
        if public in ("pa_math_gcd", "pa_math_lcm"):
            member = public.removeprefix("pa_math_")
            if imports.count(f"math|{member}|{public}|int,int|int|,") != 1:
                raise ValueError(f"missing native integer ABI for {public}")
            sig = "iii"
        elif public == "pa_pow_i64":
            # A backend machine call, checked by the typed C probe and both callers.
            sig = "iii"
        if sig not in ("ii", "iii"):
            raise ValueError(f"unexpected ABI for {public}: {sig}")
        rows[public] = (sig[0], sig[1:])
    signatures.check_signatures(ROOT, rows)
    check_source(SOURCE.read_text(), rows)


def check_source(source, rows):
    functions = ast.parse(source).body
    if [getattr(f, "name", None) for f in functions] != list(KERNELS):
        raise ValueError("unexpected module definition or initialization")
    for f in functions:
        if (not isinstance(f, ast.FunctionDef) or f.decorator_list or not f.returns
                or ast.unparse(f.returns) != "int" or any(isinstance(n, ast.Call) for n in ast.walk(f))):
            raise ValueError(f"not an integer leaf: {f.name}")
        args = f.args
        if (args.defaults or args.vararg or args.kwarg or args.kwonlyargs or args.posonlyargs
                or len(args.args) != len(rows[KERNELS[f.name]][1])
                or any(not a.annotation or ast.unparse(a.annotation) != "int" for a in args.args)):
            raise ValueError(f"unexpected integer arguments: {f.name}")


def symbols(path, *flags):
    return [line.split() for line in run("nm", "-P", *flags, path).splitlines() if line.strip()]


def one_symbol(rows, name, kinds):
    matches = [row for row in rows if row[0] == name]
    if len(matches) != 1 or matches[0][1] not in kinds:
        raise ValueError(f"missing, ambiguous or invalid symbol {name}")
    return matches[0][2]


def select_function(rows, name):
    pattern = re.compile(rf"pyadamas_fn_[0-9]+{re.escape(name)}_[0-9]+")
    matches = [row[0] for row in rows if pattern.fullmatch(row[0]) and row[1] in ("t", "T")]
    if len(matches) != 1:
        raise ValueError(f"expected one compiled function for {name}: {matches}")
    return matches[0]


def leaf_assembly(text, symbol, name=None):
    # Use the ELF type and size pair, not function numbering or debug comments.
    begin = f"\t.type {symbol}, @function\n"
    end = f"\t.size {symbol}, .-{symbol}\n"
    if text.count(begin) != 1 or text.count(end) != 1:
        raise ValueError(f"invalid ELF boundaries: {symbol}")
    body, separator, _ = text.partition(begin)[2].partition(end)
    if not separator or not body.startswith(symbol + ":\n") or "\t.type " in body:
        raise ValueError(f"invalid ELF body: {symbol}")
    for call in re.findall(r"^\s*callq?\s+([^\s]+)", body, re.MULTILINE):
        if call not in ({"pa_recursion_guard"} | DIV_GUARDS.get(name, set())):
            raise ValueError(f"not a leaf: {symbol} calls {call}")
    files = [line for line in text.splitlines() if line.startswith("\t.file ")]
    return "\n".join([*files, ".text", ".p2align 5", begin + body + end,
                       '.section .note.GNU-stack,"",@progbits', ""])


def check_dependencies(undefined, name=None):
    allowed = GUARD | DIV_GUARDS.get(name, set())
    if undefined - allowed:
        raise ValueError(f"unexpected leaf dependencies: {sorted(undefined - allowed)}")


def build(work):
    asm, obj = work / "module.s", work / "module.o"
    run(COMPILER, "asm", "-O2", SOURCE.relative_to(ROOT), "-o", asm)
    run("cc", "-c", asm, "-o", obj)
    rows = symbols(obj, "--defined-only")
    exports = symbols(REFERENCE, "-g", "--defined-only")
    leaves, aliases = [], {}
    for name, public in KERNELS.items():
        one_symbol(exports, public, ("T",))
        symbol = select_function(rows, name)
        leaf = work / (name + ".o")
        run("cc", "-c", "-x", "assembler", "-", "-o", leaf, data=leaf_assembly(asm.read_text(), symbol, name))
        check_dependencies({row[0] for row in symbols(leaf, "-u")}, name)
        # Keep a private marker at the exact same address to prove final binding.
        marker = "pilot_" + name
        offset = one_symbol(symbols(leaf), symbol, ("t",))
        run("objcopy", "--add-symbol", f"{marker}=.text:0x{offset},local,function", leaf)
        run("objcopy", "--redefine-sym", f"{symbol}={public}", "--globalize-symbol", public, leaf)
        aliases[public] = marker
        leaves.append(leaf)
    # Renaming would redirect internal C references (e.g. dynamic power) back
    # to C. Weak definitions in this copy let ld bind those to the strong kernels.
    base = work / "reference.o"
    run("objcopy", *(f"--weaken-symbol={p}" for p in aliases), REFERENCE, base)
    candidate = work / "rt.o"
    run("ld", "-r", "-o", candidate, base, *leaves)
    if sorted(r[:2] for r in exports) != sorted(r[:2] for r in symbols(candidate, "-g", "--defined-only")):
        raise ValueError("public runtime exports changed")
    if sorted(symbols(REFERENCE, "-u")) != sorted(symbols(candidate, "-u")):
        raise ValueError("runtime imports changed")
    check_binding(candidate, aliases)
    return candidate, aliases


def check_binding(path, aliases):
    rows = symbols(path, "--defined-only")
    for public, marker in aliases.items():
        if one_symbol(rows, public, ("T",)) != one_symbol(rows, marker, ("t",)):
            raise ValueError(f"candidate not bound: {public}")


def test_values():
    values = {-(1 << 63), (1 << 63) - 1, 0}
    for shift in range(63):
        for delta in (-1, 0, 1):
            n = (1 << shift) + delta
            values.update((n, -n))
    rng = random.Random(0xADAA)
    values.update(rng.randrange(-(1 << 63), 1 << 63) for _ in range(1024))
    return sorted(values)


def test_pairs():
    values = test_values()
    edges = [-(1 << 63), -(1 << 63) + 1, -65536, -7, -2, -1, 0, 1, 2, 3, 63, 64, 65535, (1 << 63) - 1]
    rng = random.Random(0xC0DE)
    others = values.copy()
    rng.shuffle(others)
    return sorted(set(zip(values, others)) | {(a, b) for a in edges for b in edges})


def signed(word):
    return (word + (1 << 63)) % (1 << 64) - (1 << 63)


def expected(pairs):
    lines = []
    for a, b in pairs:
        # Match the native word contract, not Python arbitrary precision or negative powers.
        power = 0 if b < 0 else pow(a, b, 1 << 64)
        row = (a.bit_length(), a.bit_count(), abs(a), power, math.gcd(a, b), math.lcm(a, b))
        lines.append(" ".join(str(signed(n)) for n in row))
    return "\n".join(lines) + "\n"


def literal(n):
    return str(n) if n != -(1 << 63) else "-9223372036854775807 - 1"


def verify_calls(exe, aliases, candidate, *, probe=False):
    if candidate:
        check_binding(exe, aliases)
    elif any(row[0] in aliases.values() for row in symbols(exe)):
        raise ValueError("reference unexpectedly bound to the pilot")
    # Only count the direct consumer, never an unrelated call inside rt.o.
    code = run("objdump", "-d", exe)
    callers = {name: set() for name in aliases}
    origin = ""
    for line in code.splitlines():
        if line.endswith(">:"):
            origin = line.partition("<")[2][:-2]
        elif "call" in line:
            match = re.search(r"\bcallq?\s+[0-9a-f]+ <(\w+)>", line)
            if match and match[1] in callers:
                callers[match[1]].add(origin)
    for public, names in callers.items():
        direct = "main" in names if probe else any(n.startswith("pyadamas_fn_") for n in names)
        if not direct:
            raise ValueError(f"no direct call to {public} in {exe.name}")
    return {n for n in callers["pa_pow_i64"] if n != "main"}


def verify(work, candidate, aliases):
    values = test_pairs()
    stdin = "".join(f"{a} {b}\n" for a, b in values)
    examples = [(0, 0), (-1, 63), (255, 8), (-65536, 3), (-(1 << 63), 2),
                ((1 << 63) - 1, 7), (12, -3), (-(1 << 63), -1), (36, 48)]
    caller = work / "caller.py"
    lines = ["import math", "", "", "def show(value: int, other: int) -> None:",
             "    print(value.bit_length(), value.bit_count(), abs(value), value ** other, "
             "math.gcd(value, other), math.lcm(value, other))", "", ""]
    for a, b in examples:
        lines.append(f"show({literal(a)}, {literal(b)})")
    caller.write_text("\n".join(lines) + "\n")
    reference_power_calls = set()
    for label, runtime in (("reference", REFERENCE), ("candidate", candidate)):
        exe = work / label
        run("cc", "-std=gnu11", "-Iruntime", "bootstrap/runtime_selfhost_probe.c", runtime,
            "-lm", "-pthread", "-ldl", "-o", exe)
        internal = verify_calls(exe, aliases, runtime == candidate, probe=True)
        if runtime == REFERENCE:
            reference_power_calls = internal
        elif internal != reference_power_calls:
            raise ValueError("internal C calls to pa_pow_i64 changed target")
        if run(exe, data=stdin) != expected(values):
            raise ValueError(f"{label}: C ABI differential failed")
        for opt in ("-O0", "-O2"):
            program = work / (label + opt)
            run(COMPILER, "build", opt, "-o", program, caller, runtime=runtime)
            verify_calls(program, aliases, runtime == candidate)
            if run(program) != expected(examples):
                raise ValueError(f"{label} {opt}: native differential failed")
    return {"abi_inputs_per_runtime": len(values), "native_inputs_per_build": len(examples),
            "internal_power_callers": sorted(reference_power_calls),
            "caller_flags": ["-O0", "-O2"], "runtimes": ["reference", "candidate"]}


def main():
    if sys.platform != "linux" or platform.machine() != "x86_64":
        raise SystemExit("runtime pilot requires Linux x86-64 ELF")
    OUT.mkdir(parents=True, exist_ok=True)
    report = OUT / "verified.json"
    report.unlink(missing_ok=True)
    inputs = {"compiler": COMPILER, "reference": REFERENCE, "source": SOURCE}
    hashes = {name: sha(path) for name, path in inputs.items()}
    check_contract()
    with tempfile.TemporaryDirectory(dir=OUT) as tmp:
        work = Path(tmp)
        candidate, aliases = build(work)
        checks = verify(work, candidate, aliases)
        if hashes != {name: sha(path) for name, path in inputs.items()}:
            raise ValueError("inputs changed during verification")
        result = {"verified": True, "target": "x86_64-sysv", "compiler": run(COMPILER, "--version").strip(),
                  "kernel_flags": ["-O2"], "symbols": aliases, "checks": checks,
                  "sha256": {**hashes, "candidate": sha(candidate)}}
        pending = work / report.name
        pending.write_text(json.dumps(result, indent=2) + "\n")
        candidate.replace(OUT / "rt.o")
        pending.replace(report)
    print(f"Runtime pilot verified: {checks}; {report}")


if __name__ == "__main__":
    main()
