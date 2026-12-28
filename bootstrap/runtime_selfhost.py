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
import struct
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
MATH_SOURCE = SOURCE.with_name("scalar_math.py")
BRIDGE = ROOT / "bootstrap/runtime_selfhost_math.c"
MATH_KERNELS = {
    "rt_degrees": "pa_math_degrees",
    "rt_radians": "pa_math_radians",
    "rt_isnan": "pa_math_isnan",
    "rt_isinf": "pa_math_isinf",
    "rt_isfinite": "pa_math_isfinite",
    "rt_factorial": "pa_math_factorial",
    "rt_isqrt": "pa_math_isqrt",
}
HASH_SOURCE = SOURCE.with_name("byte_hash.py")
HASH_BRIDGE = ROOT / "bootstrap/runtime_selfhost_hash.c"
HASH_KERNELS = {"rt_fnv": "pa_hash_value"}
SOURCES = {SOURCE: KERNELS, MATH_SOURCE: MATH_KERNELS, HASH_SOURCE: HASH_KERNELS}
WRAPPED = {"rt_factorial": "pa_math_factorial", "rt_isqrt": "pa_math_isqrt", **HASH_KERNELS}
GUARD = {"pa_stack_floor", "pa_recursion_guard"}
CALL_GUARDS = {"rt_gcd": {"pa_panic_div0"},
               "rt_lcm": {"pa_panic_div0", "pa_panic_overflow"},
               "rt_fnv": {"pa_raise"}}


def run(*args, data=None, runtime=REFERENCE):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYADAMAS_", "BOOTSTRAP_"))}
    env.update(LC_ALL="C", PYADAMAS_RT_O=str(runtime), PYADAMAS_NO_PROGCACHE="1")
    return subprocess.run(args, cwd=ROOT, env=env, text=True, input=data,
                          stdout=subprocess.PIPE, check=True, timeout=60).stdout


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check_contract():
    # Native math calls are described by the lowering table, not call.rt.
    native = ast.parse((ROOT / "src/lower/native.py").read_text())
    imports = next(ast.literal_eval(n.value) for n in native.body if isinstance(n, ast.AnnAssign)
                   and isinstance(n.target, ast.Name) and n.target.id == "MOD_FUNCS")
    classes = {"int": "i", "bool": "i", "float": "f"}
    rows = {}
    for kernels in SOURCES.values():
        for public in kernels.values():
            if public.startswith("pa_math_"):
                member = public.removeprefix("pa_math_")
                prefix = f"math|{member}|{public}|"
                matches = [row.split("|") for row in imports if row.startswith(prefix)]
                if len(matches) != 1:
                    raise ValueError(f"missing or ambiguous math ABI for {public}")
                _, _, _, params, result, _ = matches[0]
                sig = classes[result] + "".join(classes[p] for p in params.split(","))
            elif public == "pa_pow_i64":
                sig = "iii"  # Backend machine call, checked by typed C probe and callers.
            else:
                sig = runtime_entry(public).signature
            if sig not in ("ii", "iii", "ff", "if") or public in rows:
                raise ValueError(f"duplicate or unexpected ABI for {public}: {sig}")
            rows[public] = (sig[0], sig[1:])
    signatures.check_signatures(ROOT, rows)
    for source, kernels in SOURCES.items():
        check_source(source.read_text(), rows, kernels)


def check_borrowed_bytes(f):
    # Only allow the borrowed pointer as the base of a direct byte read.
    data = f.args.args[0].arg
    for parent in ast.walk(f):
        if isinstance(parent, ast.Subscript) and not isinstance(parent.ctx, ast.Load):
            raise ValueError("borrowed bytes are read-only")
        for child in ast.iter_child_nodes(parent):
            if isinstance(child, ast.Name) and child.id == data:
                if not isinstance(parent, ast.Subscript) or parent.value is not child:
                    raise ValueError("borrowed pointer escaped")


def check_source(source, rows, kernels=KERNELS):
    functions = ast.parse(source).body
    if [getattr(f, "name", None) for f in functions] != list(kernels):
        raise ValueError("unexpected module definition or initialization")
    types = {"i": "int", "f": "float", "p": "ptr[u8]"}
    for f in functions:
        result, params = rows[kernels[f.name]]
        if f.name == "rt_fnv":
            if (result, params) != ("i", "ii"):
                raise ValueError("invalid hash dispatch ABI")
            params = "pi"  # The C adapter converts kind/value to borrowed data/size.
        if (not isinstance(f, ast.FunctionDef) or f.decorator_list or not f.returns
                or ast.unparse(f.returns) != types[result] or any(isinstance(n, ast.Call) for n in ast.walk(f))):
            raise ValueError(f"not a scalar leaf: {f.name}")
        args = f.args
        if (args.defaults or args.vararg or args.kwarg or args.kwonlyargs or args.posonlyargs
                or len(args.args) != len(params)
                or any(not a.annotation or ast.unparse(a.annotation) != types[t]
                       for a, t in zip(args.args, params))):
            raise ValueError(f"unexpected scalar arguments: {f.name}")
        if params == "pi":
            check_borrowed_bytes(f)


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


def pointer_metadata(text, body):
    # ptr.load emits a null guard backed by immortal strings plus a GC scan mask.
    # Retain only the local literal pool and the referenced read-only mask.
    section = '\t.section .data.rel.ro,"aw",@progbits\n'
    if not text.startswith(section) or section not in text[len(section):]:
        raise ValueError("missing pointer guard literals")
    literals = section + text[len(section):].partition(section)[0]
    if any(not re.fullmatch(r"(?:[.]Lstr[0-9]+(?:_c)?:|\t[.](?:align|quad|long|ascii|byte) .+)", line)
           for line in literals[len(section):].splitlines() if line):
        raise ValueError("unexpected pointer literal data")
    masks = re.findall(r"([.]Lscanmask[0-9]+)\(%rip\)", body)
    if len(masks) != 1:
        raise ValueError("expected one pointer scan mask")
    label = masks[0]
    blocks = re.findall(rf"^{re.escape(label)}:\n((?:\t[.]quad 0x[0-9a-fA-F]+\n)+)\t[.]popsection$",
                        text, re.MULTILINE)
    if len(blocks) != 1:
        raise ValueError("invalid pointer scan mask")
    return literals + f".section .rodata\n.align 8\n{label}:\n{blocks[0]}"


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
        if call not in ({"pa_recursion_guard"} | CALL_GUARDS.get(name, set())):
            raise ValueError(f"not a leaf: {symbol} calls {call}")
    files = [line for line in text.splitlines() if line.startswith("\t.file ")]
    data = pointer_metadata(text, body) if name == "rt_fnv" else ""
    return "\n".join([*files, data, ".text", ".p2align 5", begin + body + end,
                       '.section .note.GNU-stack,"",@progbits', ""])


def check_dependencies(undefined, name=None):
    allowed = GUARD | CALL_GUARDS.get(name, set())
    if name == "rt_fnv":
        allowed |= {"pa_frame_top", "_GLOBAL_OFFSET_TABLE_"}
    if undefined - allowed:
        raise ValueError(f"unexpected leaf dependencies: {sorted(undefined - allowed)}")


def compile_leaves(work, source, kernels, exports):
    asm, obj = work / (source.stem + ".s"), work / (source.stem + ".o")
    run(COMPILER, "asm", "-O2", source.relative_to(ROOT), "-o", asm)
    run("cc", "-c", asm, "-o", obj)
    rows = symbols(obj, "--defined-only")
    text = asm.read_text()
    for name, public in kernels.items():
        one_symbol(exports, public, ("T",))
        symbol = select_function(rows, name)
        leaf = work / (name + ".o")
        run("cc", "-c", "-x", "assembler", "-", "-o", leaf, data=leaf_assembly(text, symbol, name))
        check_dependencies({row[0] for row in symbols(leaf, "-u")}, name)
        target = public
        if name in WRAPPED:
            target = "kernel_" + name
        else:
            offset = one_symbol(symbols(leaf), symbol, ("t",))
            run("objcopy", "--add-symbol", f"pilot_{name}=.text:0x{offset},local,function", leaf)
        run("objcopy", "--redefine-sym", f"{symbol}={target}", "--globalize-symbol", target, leaf)
        yield leaf


def build(work):
    exports = symbols(REFERENCE, "-g", "--defined-only")
    leaves = []
    aliases = {}
    for source, kernels in SOURCES.items():
        leaves.extend(compile_leaves(work, source, kernels, exports))
        aliases.update({public: "pilot_" + name for name, public in kernels.items()})
    bridge = work / "bridge.o"
    adapters = []
    for source in (BRIDGE, HASH_BRIDGE):
        obj = work / (source.stem + ".o")
        run("cc", "-std=gnu11", "-Iruntime", "-O2", "-fno-optimize-sibling-calls",
            "-c", source, "-o", obj)
        adapters.append(obj)
    run("ld", "-r", "-o", bridge, *adapters)
    imports = {row[0] for row in symbols(bridge, "-u")}
    if imports != {"pa_raise_c", "dict_hash_value"} | {"kernel_" + name for name in WRAPPED}:
        raise ValueError(f"unexpected bridge dependencies: {imports}")
    # Renaming would redirect internal C references (e.g. dynamic power) back
    # to C. Weak definitions in this copy let ld bind those to the strong kernels.
    base = work / "reference.o"
    run("objcopy", *(f"--weaken-symbol={p}" for p in aliases), REFERENCE, base)
    candidate = work / "rt.o"
    run("ld", "-r", "-o", candidate, base, bridge, *leaves)
    private = [prefix + name for name in sorted(WRAPPED) for prefix in ("kernel_", "pilot_")]
    run("objcopy", *(f"--localize-symbol={s}" for s in private), candidate)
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


def probe_vectors(pairs):
    # Supply binary64 words directly, including signed zeros, subnormals and NaN payloads.
    edges = [0, 1, 0x000fffffffffffff, 0x0010000000000000, 0x3ff0000000000000,
             0x7fefffffffffffff, 0x7ff0000000000000, 0x7ff8000000000001, 0x7ff0000000000001]
    words = [word | sign for word in edges for sign in (0, 1 << 63)]
    limits = list(range(68)) + [(1 << 63) - 1]
    for root in (10, 255, 65536, 3037000499):
        limits.extend([root * root + delta for delta in (-1, 0, 1)])
    rng = random.Random(0xA61)
    inputs, outputs = [], []
    for i, ((a, b), row) in enumerate(zip(pairs, expected(pairs).splitlines(), strict=True)):
        n = limits[i] if i < len(limits) else rng.getrandbits(63)
        word = words[i] if i < len(words) else rng.getrandbits(64)
        x = struct.unpack(">d", word.to_bytes(8, "big"))[0]
        inputs.append(f"{a} {b} {n} {word:016x}\n")
        fact = signed(math.factorial(n)) if n < 66 else 0
        flags = f"{int(math.isnan(x))} {int(math.isinf(x))} {int(math.isfinite(x))}"
        deg = struct.pack(">d", math.degrees(x)).hex()
        rad = struct.pack(">d", math.radians(x)).hex()
        outputs.append(f"{row} {fact} {math.isqrt(n)} {flags} {deg} {rad}\n")
    return "".join(inputs), "".join(outputs)


def verify_calls(exe, aliases, candidate, *, probe=False):
    if candidate:
        check_binding(exe, aliases)
    elif any(row[0] in aliases.values() for row in symbols(exe)):
        raise ValueError("reference unexpectedly bound to the pilot")
    # Only count the direct consumer, never an unrelated call inside rt.o.
    code = run("objdump", "-d", exe)
    callers = {name: set() for name in aliases}
    kernels = {"kernel_" + name: public for name, public in WRAPPED.items()} if candidate else {}
    origin = ""
    for line in code.splitlines():
        if line.endswith(">:"):
            origin = line.partition("<")[2][:-2]
        elif "call" in line:
            match = re.search(r"\bcallq?\s+[0-9a-f]+ <(\w+)>", line)
            if match and match[1] in callers:
                callers[match[1]].add(origin)
            if match and kernels.get(match[1]) == origin:
                del kernels[match[1]]
    if kernels:
        raise ValueError(f"missing calls from C boundary to kernels: {kernels}")
    for public, names in callers.items():
        direct = "main" in names if probe else any(n.startswith("pyadamas_fn_") for n in names)
        if not direct:
            raise ValueError(f"no direct call to {public} in {exe.name}")
    return {n for n in callers["pa_pow_i64"] if n != "main"}


def string_hash(data):
    # Independent unsigned oracle for the runtime dictionary hash, not Python hash().
    mask = (1 << 64) - 1
    h = 1469598103934665603
    for byte in data:
        h = ((h ^ byte) * 1099511628211) & mask
    h = ((h ^ (h >> 30)) * 0xbf58476d1ce4e5b9) & mask
    h = ((h ^ (h >> 27)) * 0x94d049bb133111eb) & mask
    return signed(h ^ (h >> 31)) or 1


def hash_vectors():
    page = os.sysconf("SC_PAGE_SIZE")
    source = bytes((i * 197 + 13) & 255 for i in range(page))
    lengths = [*range(258), 511, 512, 513, page - 1, page]
    inputs, outputs = [], []
    for size in lengths:
        for edge in (0, 1):
            start = page - size if edge else 0
            inputs.append(f"{size} {edge}\n")
            outputs.append(f"{string_hash(source[start:start + size])}\n")
    return "".join(inputs), "".join(outputs)


def verify(work, candidate, aliases):
    values = test_pairs()
    stdin, oracle = probe_vectors(values)
    hash_input, hash_oracle = hash_vectors()
    examples = [(0, 0), (-1, 63), (255, 8), (-65536, 3), (-(1 << 63), 2),
                ((1 << 63) - 1, 7), (12, -3), (-(1 << 63), -1), (36, 48)]
    caller = work / "caller.py"
    lines = (ROOT / "bootstrap/runtime_selfhost_calls.py").read_text().splitlines()
    lines += ["", "", "def show(value: int, other: int) -> None:",
             "    print(value.bit_length(), value.bit_count(), abs(value), value ** other, "
             "math.gcd(value, other), math.lcm(value, other))", "", ""]
    for a, b in examples:
        lines.append(f"show({literal(a)}, {literal(b)})")
    lines.extend(["check_hash()", "check_math()"])
    caller.write_text("\n".join(lines) + "\n")
    reference_power_calls = set()
    native_outputs = {}
    for label, runtime in (("reference", REFERENCE), ("candidate", candidate)):
        exe = work / label
        run("cc", "-std=gnu11", "-Iruntime", "bootstrap/runtime_selfhost_probe.c", runtime,
            "-lm", "-pthread", "-ldl", "-o", exe)
        internal = verify_calls(exe, aliases, runtime == candidate, probe=True)
        if runtime == REFERENCE:
            reference_power_calls = internal
        elif internal != reference_power_calls:
            raise ValueError("internal C calls to pa_pow_i64 changed target")
        if run(exe, "--hash", data=hash_input) != hash_oracle:
            raise ValueError(f"{label}: guarded byte hash mismatch")
        actual = run(exe, data=stdin)
        if actual != oracle:
            for i, (got, want) in enumerate(zip(actual.splitlines(), oracle.splitlines(), strict=True)):
                if got != want:
                    raise ValueError(f"{label} ABI row {i}: {got!r} != {want!r}")
            raise ValueError(f"{label}: ABI output format mismatch")
        for opt in ("-O0", "-O2"):
            program = work / (label + opt)
            run(COMPILER, "build", opt, "-o", program, caller, runtime=runtime)
            verify_calls(program, aliases, runtime == candidate)
            output = run(program)
            if runtime == REFERENCE:
                native_outputs[opt] = output
            if (not output.startswith(expected(examples)) or output != native_outputs[opt]
                    or output.count("factorial() not defined for negative values\n") != 2
                    or output.count("isqrt() argument must be nonnegative\n") != 2
                    or not output.endswith("362880 3\n")):
                raise ValueError(f"{label} {opt}: native differential failed")
    return {"abi_inputs_per_runtime": len(values), "native_inputs_per_build": len(examples) + 12,
            "guarded_hash_cases_per_runtime": hash_input.count("\n"),
            "native_integer_pairs_per_build": len(examples),
            "native_math_inputs_per_build": 6, "caught_value_errors_per_build": 4,
            "internal_power_callers": sorted(reference_power_calls),
            "caller_flags": ["-O0", "-O2"], "runtimes": ["reference", "candidate"]}


def main():
    if sys.platform != "linux" or platform.machine() != "x86_64":
        raise SystemExit("runtime pilot requires Linux x86-64 ELF")
    OUT.mkdir(parents=True, exist_ok=True)
    report = OUT / "verified.json"
    report.unlink(missing_ok=True)
    inputs = {"compiler": COMPILER, "reference": REFERENCE, "source": SOURCE,
              "math_source": MATH_SOURCE, "exception_bridge": BRIDGE,
              "byte_source": HASH_SOURCE, "hash_bridge": HASH_BRIDGE}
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
