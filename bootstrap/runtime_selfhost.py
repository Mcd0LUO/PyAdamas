"""Opt-in Linux x86-64 runtime pilot. Never replace the default rt.o."""
import ast
import hashlib
import json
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
KERNELS = {"rt_bit_length": "pa_int_bit_length", "rt_bit_count": "pa_int_bit_count"}
GUARD = {"pa_stack_floor", "pa_recursion_guard"}


def run(*args, data=None, runtime=REFERENCE):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYADAMAS_", "BOOTSTRAP_"))}
    env.update(LC_ALL="C", PYADAMAS_RT_O=str(runtime), PYADAMAS_NO_PROGCACHE="1")
    return subprocess.run(args, cwd=ROOT, env=env, text=True, input=data,
                          stdout=subprocess.PIPE, check=True, timeout=60).stdout


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check_contract():
    rows = {}
    for public in KERNELS.values():
        sig = runtime_entry(public).signature
        if sig != "ii":
            raise ValueError(f"unexpected ABI for {public}: {sig}")
        rows[public] = (sig[0], sig[1:])
    signatures.check_signatures(ROOT, rows)
    functions = ast.parse(SOURCE.read_text()).body
    if [getattr(f, "name", None) for f in functions] != list(KERNELS):
        raise ValueError("unexpected module definition or initialization")
    for f in functions:
        if (not isinstance(f, ast.FunctionDef) or f.decorator_list
                or ast.unparse(f.args) != "value: int" or not f.returns
                or ast.unparse(f.returns) != "int" or any(isinstance(n, ast.Call) for n in ast.walk(f))):
            raise ValueError(f"not an integer leaf: {f.name}")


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


def leaf_assembly(text, symbol):
    # Use the ELF type and size pair, not function numbering or debug comments.
    begin = f"\t.type {symbol}, @function\n"
    end = f"\t.size {symbol}, .-{symbol}\n"
    if text.count(begin) != 1 or text.count(end) != 1:
        raise ValueError(f"invalid ELF boundaries: {symbol}")
    body, separator, _ = text.partition(begin)[2].partition(end)
    if not separator or not body.startswith(symbol + ":\n") or "\t.type " in body:
        raise ValueError(f"invalid ELF body: {symbol}")
    for call in re.findall(r"^\s*callq?\s+([^\s]+)", body, re.MULTILINE):
        if call != "pa_recursion_guard":
            raise ValueError(f"not a leaf: {symbol} calls {call}")
    files = [line for line in text.splitlines() if line.startswith("\t.file ")]
    return "\n".join([*files, ".text", ".p2align 5", begin + body + end,
                       '.section .note.GNU-stack,"",@progbits', ""])


def check_dependencies(undefined):
    if undefined - GUARD:
        raise ValueError(f"unexpected leaf dependencies: {sorted(undefined - GUARD)}")


def build(work):
    asm, obj = work / "module.s", work / "module.o"
    run(COMPILER, "asm", "-O2", SOURCE.relative_to(ROOT), "-o", asm)
    run("cc", "-c", asm, "-o", obj)
    rows = symbols(obj, "--defined-only")
    exports = symbols(REFERENCE, "-g", "--defined-only")
    leaves, rename, aliases = [], [], {}
    for name, public in KERNELS.items():
        one_symbol(exports, public, ("T",))
        symbol = select_function(rows, name)
        leaf = work / (name + ".o")
        run("cc", "-c", "-x", "assembler", "-", "-o", leaf, data=leaf_assembly(asm.read_text(), symbol))
        check_dependencies({row[0] for row in symbols(leaf, "-u")})
        # Keep a private marker at the exact same address to prove final binding.
        marker = "pilot_" + name
        offset = one_symbol(symbols(leaf), symbol, ("t",))
        run("objcopy", "--add-symbol", f"{marker}=.text:0x{offset},local,function", leaf)
        run("objcopy", "--redefine-sym", f"{symbol}={public}", "--globalize-symbol", public, leaf)
        aliases[public] = marker
        leaves.append(leaf)
        rename.extend(["--redefine-sym", f"{public}=reference_{public}"])
    base = work / "reference.o"
    run("objcopy", *rename, REFERENCE, base)
    run("objcopy", *(f"--localize-symbol=reference_{p}" for p in aliases), base)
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


def expected(values):
    return "".join(f"{n.bit_length()} {n.bit_count()}\n" for n in values)


def verify_calls(exe, aliases, candidate):
    if candidate:
        check_binding(exe, aliases)
    elif any(row[0] in aliases.values() for row in symbols(exe)):
        raise ValueError("reference unexpectedly bound to the pilot")
    code = run("objdump", "-d", exe)
    for public in aliases:
        if not re.search(rf"\bcallq?\s+[0-9a-f]+ <{public}>", code):
            raise ValueError(f"no direct call to {public} in {exe.name}")


def verify(work, candidate, aliases):
    values = test_values()
    stdin = "".join(f"{x}\n" for x in values)
    examples = [0, -1, 255, -65536, -(1 << 63), (1 << 63) - 1]
    caller = work / "caller.py"
    lines = ["def show(value: int) -> None:", "    print(value.bit_length(), value.bit_count())", "", ""]
    for number in examples:
        arg = str(number) if number != -(1 << 63) else "-9223372036854775807 - 1"
        lines.append(f"show({arg})")
    caller.write_text("\n".join(lines) + "\n")
    for label, runtime in (("reference", REFERENCE), ("candidate", candidate)):
        exe = work / label
        run("cc", "-std=gnu11", "-Iruntime", "bootstrap/runtime_selfhost_probe.c", runtime,
            "-lm", "-pthread", "-ldl", "-o", exe)
        verify_calls(exe, aliases, runtime == candidate)
        if run(exe, data=stdin) != expected(values):
            raise ValueError(f"{label}: C ABI differential failed")
        for opt in ("-O0", "-O2"):
            program = work / (label + opt)
            run(COMPILER, "build", opt, "-o", program, caller, runtime=runtime)
            verify_calls(program, aliases, runtime == candidate)
            if run(program) != expected(examples):
                raise ValueError(f"{label} {opt}: native differential failed")
    return {"abi_inputs_per_runtime": len(values), "native_inputs_per_build": len(examples),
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
