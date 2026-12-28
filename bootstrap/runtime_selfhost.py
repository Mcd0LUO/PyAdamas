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
TEXT_SOURCE = SOURCE.with_name("text.py")
TEXT_BRIDGE = ROOT / "bootstrap/runtime_selfhost_text.c"
# Public ABI followed by the argument classes at the private kernel boundary.
TEXT_ABI = {
    "rt_equal": ("pa_str_eq", "ipp", "ppi"),
    "rt_compare": ("pa_str_cmp", "ipp", "pipi"),
    "rt_match": ("pa_bytes_method", "ipiiii", "pipii"),
    "rt_classify": ("pa_str_method", "ipiiii", "pii"),
    "rt_decode": ("pa_ord", "ip", "pi"),
    "rt_encode": ("str_cp_encode", "iip", "i"),
    # w: a single write-only byte pointer followed by its capacity.
    "rt_concat": ("pa_str_concat", "ppp", "pipiwi"),
    "rt_slice": ("pa_str_slice", "ppiii", "piiiiwi"),
    "rt_bytes_slice": ("pa_bytes_slice", "ppiii", "piiiwi"),
    "rt_hex": ("pa_bytes_hex", "pp", "piwi"),
    "rt_case": ("pa_str_method", "ipiiii", "piiwi"),
    "rt_trim": ("pa_str_method", "ipiiii", "pipii"),
    "rt_replace": ("pa_str_method", "ipiiii", "pipipiiiwi"),
    "rt_cp_index": ("pa_str_method", "ipiiii", "pii"),
    "rt_kmp": ("pa_str_method", "ipiiii", "pipiisi"),
    "rt_run_end": ("pa_str_method", "ipiiii", "piii"),
}
TEXT_KERNELS = {k: entry[0] for k, entry in TEXT_ABI.items()}
CONTAINER_SOURCE = SOURCE.with_name("containers.py")
CONTAINER_BRIDGE = ROOT / "bootstrap/runtime_selfhost_containers.c"
# Public ABI followed by argument classes at the private kernel boundary.
CONTAINER_ABI = {
    "rt_contains_i64": ("pa_list_contains_i64", "ipi", "qii"),
    "rt_contains_f64": ("pa_list_contains_f64", "ipf", "qii"),
    "rt_list_index": ("pa_list_index", "ipiiii", "qiiii"),
    "rt_list_count": ("pa_list_count", "ipii", "qii"),
    "rt_reverse_words": ("pa_list_reversed", "pp", "qioi"),
    "rt_range_contains": ("pa_range_contains", "ipi", "iiiii"),
    "rt_range_sum": ("pa_range_sum_i64", "ipi", "iiii"),
    "rt_range_any": ("pa_range_any", "ip", "iii"),
    "rt_range_all": ("pa_range_all", "ip", "iii"),
}
CONTAINER_KERNELS = {k: entry[0] for k, entry in CONTAINER_ABI.items()}
# Additional private kernels share both existing method entry points.
SHARED_METHOD_KERNELS = ("rt_case", "rt_trim", "rt_replace", "rt_kmp", "rt_run_end")
METHOD_KERNELS = (*SHARED_METHOD_KERNELS, "rt_cp_index")
FALLBACKS = ("pa_bytes_method", "pa_str_method", "pa_str_concat", "pa_str_slice", "pa_bytes_slice",
             "pa_list_index", "pa_list_count", "pa_list_reversed")
POINTER_KERNELS = {"rt_fnv"} | {k for k, (_, _, args) in TEXT_ABI.items() if "p" in args}
POINTER_KERNELS.update(k for k, (_, _, args) in CONTAINER_ABI.items() if "q" in args or "o" in args)
SOURCES = {SOURCE: KERNELS, MATH_SOURCE: MATH_KERNELS, HASH_SOURCE: HASH_KERNELS,
           TEXT_SOURCE: TEXT_KERNELS, CONTAINER_SOURCE: CONTAINER_KERNELS}
WRAPPED = {"rt_factorial": "pa_math_factorial", "rt_isqrt": "pa_math_isqrt", **HASH_KERNELS,
           **TEXT_KERNELS, **CONTAINER_KERNELS}
GUARD = {"pa_stack_floor", "pa_recursion_guard"}
CALL_GUARDS = {"rt_gcd": {"pa_panic_div0"},
               "rt_lcm": {"pa_panic_div0", "pa_panic_overflow"},
               "rt_range_contains": {"pa_panic_div0"},
               **{name: {"pa_raise"} for name in POINTER_KERNELS}}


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
        for name, public in kernels.items():
            if name in TEXT_ABI:
                sig = TEXT_ABI[name][1]
                if public not in ("pa_str_eq", "pa_str_cmp", "str_cp_encode") and runtime_entry(public).signature != sig:
                    raise ValueError(f"unexpected text ABI for {public}")
            elif name in CONTAINER_ABI:
                sig = CONTAINER_ABI[name][1]
                if runtime_entry(public).signature != sig:
                    raise ValueError(f"unexpected container ABI for {public}")
            elif public.startswith("pa_math_"):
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
            if name in METHOD_KERNELS:
                if rows.get(public) != (sig[0], sig[1:]) or (
                        name in SHARED_METHOD_KERNELS and runtime_entry("pa_bytes_method").signature != sig):
                    raise ValueError(f"incompatible shared method ABI: {name}")
                continue
            if (name not in TEXT_ABI and name not in CONTAINER_ABI and sig not in ("ii", "iii", "ff", "if")) or public in rows:
                raise ValueError(f"duplicate or unexpected ABI for {public}: {sig}")
            rows[public] = (sig[0], sig[1:])
    if runtime_entry("pa_bytes_concat").signature != "ppp":
        raise ValueError("unexpected bytes concat ABI")
    rows["pa_bytes_concat"] = ("p", "pp")
    # The catalog checker covers pa_*; the C probe checks str_cp_encode exactly.
    signatures.check_signatures(ROOT, {k: v for k, v in rows.items() if k.startswith("pa_")})
    for source, kernels in SOURCES.items():
        check_source(source.read_text(), rows, kernels)


def check_borrowed_bytes(f, params):
    if "w" in params and (params.count("w") != 1 or not params.endswith("wi")):
        raise ValueError("expected one output pointer followed by capacity")
    if "o" in params and (params.count("o") != 1 or not params.endswith("oi")):
        raise ValueError("expected one word output pointer followed by capacity")
    stores = {node.targets[0] for node in ast.walk(f)
              if isinstance(node, ast.Assign) and len(node.targets) == 1}
    if "s" in params and (f.name != "rt_kmp" or params != "pipiisi"):
        raise ValueError("unexpected mutable scratch storage")
    pointers = {a.arg: t for a, t in zip(f.args.args, params) if t in "pqwso"}
    writes = 0
    word_writes = 0
    for node in ast.walk(f):
        if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name):
            mode = pointers.get(node.value.id)
            if mode == "w":
                if node not in stores or isinstance(node.slice, ast.Slice):
                    raise ValueError("output bytes are write-only")
                writes += 1
            elif mode == "o":
                if node not in stores or isinstance(node.slice, ast.Slice):
                    raise ValueError("output words are write-only")
                word_writes += 1
            elif mode == "s":
                if isinstance(node.slice, ast.Slice) or (node not in stores and not isinstance(node.ctx, ast.Load)):
                    raise ValueError("scratch permits only indexed word loads and stores")
            elif not isinstance(node.ctx, ast.Load):
                raise ValueError("borrowed bytes are read-only")
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.Name) and child.id in pointers:
                if not isinstance(node, ast.Subscript) or node.value is not child:
                    raise ValueError("borrowed pointer escaped")
    if "w" in params and not writes:
        raise ValueError("missing output store")
    if "o" in params and not word_writes:
        raise ValueError("missing output store")


def check_source(source, rows, kernels=KERNELS):
    functions = ast.parse(source).body
    if [getattr(f, "name", None) for f in functions] != list(kernels):
        raise ValueError("unexpected module definition or initialization")
    types = {"i": "int", "f": "float", "p": "ptr[u8]", "w": "ptr[u8]", "s": "ptr[int]",
             "q": "ptr[int]", "o": "ptr[int]"}
    for f in functions:
        result, params = rows[kernels[f.name]]
        if f.name in TEXT_ABI:
            result, params = "i", TEXT_ABI[f.name][2]
        elif f.name in CONTAINER_ABI:
            result, params = "i", CONTAINER_ABI[f.name][2]
        elif f.name == "rt_fnv":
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
        if any(c in params for c in "pqwso"):
            check_borrowed_bytes(f, params)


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
    data = pointer_metadata(text, body) if name in POINTER_KERNELS else ""
    return "\n".join([*files, data, ".text", ".p2align 5", begin + body + end,
                       '.section .note.GNU-stack,"",@progbits', ""])


def check_dependencies(undefined, name=None):
    allowed = GUARD | CALL_GUARDS.get(name, set())
    if name in POINTER_KERNELS:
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


def reference_aliases(exports):
    # Accept only a section whose start is the original function. The linker
    # can then resolve both the strong wrapper and its private C fallback.
    table = run("objdump", "-t", REFERENCE).splitlines()
    options = []
    for public in FALLBACKS:
        one_symbol(exports, public, ("T",))
        rows = [line.split() for line in table if line.endswith(" " + public)]
        section = ".text." + public
        if (len(rows) != 1 or len(rows[0]) != 6 or rows[0][2:4] != ["F", section]
                or int(rows[0][0], 16) != 0):
            raise ValueError(f"unexpected fallback section for {public}")
        options.extend(["--add-symbol", f"original_{public}={section}:0,global,function"])
    return options


def build(work):
    exports = symbols(REFERENCE, "-g", "--defined-only")
    leaves = []
    aliases = {}
    for source, kernels in SOURCES.items():
        leaves.extend(compile_leaves(work, source, kernels, exports))
        aliases.update({public: "pilot_" + name for name, public in kernels.items() if name not in METHOD_KERNELS})
    one_symbol(exports, "pa_bytes_concat", ("T",))
    aliases["pa_bytes_concat"] = "pilot_rt_bytes_concat"
    bridge = work / "bridge.o"
    adapters = []
    for source in (BRIDGE, HASH_BRIDGE, TEXT_BRIDGE, CONTAINER_BRIDGE):
        obj = work / (source.stem + ".o")
        run("cc", "-std=gnu11", "-Iruntime", "-O2", "-fno-optimize-sibling-calls",
            "-c", source, "-o", obj)
        adapters.append(obj)
    run("ld", "-r", "-o", bridge, *adapters)
    imports = {row[0] for row in symbols(bridge, "-u")}
    required = {"pa_raise_c", "dict_hash_value", "panic_c", "slice_bounds", "str_alloc_raw",
                "str_cp_to_byte", "str_seal_n", "pa_rc_temp", "pa_rc_temp_take", "pa_env_str_fused", "pa_rc_inc"} | {"kernel_" + name for name in WRAPPED}
    required.update({"pa_rt_join_flat", "pa_list_new", "pa_list_append", "pa_rc_mark", "pa_rc_cleanup", "str_new", "str_new_bytes"})
    required.update("original_" + p for p in FALLBACKS)
    if imports - {"memcpy", "__stack_chk_fail"} != required:
        raise ValueError(f"unexpected bridge dependencies: {imports}")
    # Renaming would redirect internal C references (e.g. dynamic power) back
    # to C. Weak definitions in this copy let ld bind those to the strong kernels.
    base = work / "reference.o"
    run("objcopy", *reference_aliases(exports), *(f"--weaken-symbol={p}" for p in aliases), REFERENCE, base)
    candidate = work / "rt.o"
    run("ld", "-r", "-o", candidate, base, bridge, *leaves)
    private = ["kernel_" + name for name in sorted(WRAPPED)]
    private.extend("pilot_" + name for name in sorted(WRAPPED) if name not in METHOD_KERNELS)
    private.append("pilot_rt_bytes_concat")
    private.extend("original_" + p for p in FALLBACKS)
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
    callers["pa_chr"] = set()
    kernels = {("kernel_" + name, public) for name, public in WRAPPED.items()} if candidate else set()
    if candidate:
        kernels.add(("kernel_rt_concat", "pa_bytes_concat"))
        kernels.update(("kernel_" + name, "pa_bytes_method") for name in SHARED_METHOD_KERNELS)
        # The long search and tokenization leaves are shared via private C helpers.
        for name, helper in (("rt_kmp", "match_range"), ("rt_run_end", "split_parts")):
            for owner in ("pa_str_method", "pa_bytes_method"):
                kernels.discard(("kernel_" + name, owner))
                kernels.add((helper, owner))
            kernels.add(("kernel_" + name, helper))
        kernels.update({("join_parts", "pa_str_method"), ("join_parts", "pa_bytes_method"),
                        ("replace_long", "pa_str_method"), ("replace_long", "pa_bytes_method"),
                        ("match_range", "split_parts"), ("match_range", "replace_long"),
                        ("kernel_rt_match", "match_range"), ("kernel_rt_concat", "append_pair"),
                        ("append_pair", "join_parts"), ("append_pair", "replace_long")})
    origin = ""
    for line in code.splitlines():
        if line.endswith(">:"):
            origin = line.partition("<")[2][:-2]
        elif "call" in line:
            match = re.search(r"\bcallq?\s+[0-9a-f]+ <(\w+)>", line)
            if match and match[1] in callers:
                callers[match[1]].add(origin)
            if match:
                kernels.discard((match[1], origin))
    if kernels:
        raise ValueError(f"missing calls from C boundary to kernels: {kernels}")
    for public in aliases:
        names = callers[public]
        direct = "main" in names if probe else any(n.startswith("pyadamas_fn_") for n in names)
        if not probe and public == "str_cp_encode":
            direct = "pa_cp_str" in names and any(n.startswith("pyadamas_fn_") for n in callers["pa_chr"])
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


def text_vectors():
    page = os.sysconf("SC_PAGE_SIZE")
    source = bytes(((i % 8) * 43) & 255 for i in range(page))
    inputs, outputs = [], []
    for n in (0, 1, 2, 3, 7, 8, 9, 15, 16, 31, 32, 33, 65, 257, page):
        for m in (0, 1, 2, 7, 8, 9, 32, 33, 256, n):
            for edge in range(4):
                a = source[page - n:] if edge & 1 else source[:n]
                b = source[page - m:] if edge & 2 else source[:m]
                for lo, hi in ((0, n), (-9, -1), (2, n + 1), (n + 1, n), (-n - 1, -n - 2)):
                    inputs.append(f"{n} {m} {edge} {lo} {hi}\n")
                    row = (a == b, (a > b) - (a < b), a.find(b, lo, hi), a.rfind(b, lo, hi),
                           a.startswith(b), a.endswith(b), a.count(b, lo, hi), a.isascii())
                    outputs.append(" ".join(str(int(v)) for v in row) + "\n")
    return "".join(inputs), "".join(outputs)


def verify_writers(work, candidate):
    # Keep private entry points out of the published symbol table.
    probe_obj = work / "writers.o"
    exe = work / "writers"
    writers = ["kernel_" + k for k, (_, _, args) in TEXT_ABI.items() if "w" in args]
    writers.extend(("kernel_rt_trim", "kernel_rt_kmp", "kernel_rt_run_end"))
    writers.extend("kernel_" + name for name in CONTAINER_ABI)
    run("objcopy", *("--globalize-symbol=" + k for k in writers), candidate, probe_obj)
    run("cc", "-std=gnu11", "bootstrap/runtime_selfhost_write_probe.c", probe_obj,
        "-lm", "-pthread", "-ldl", "-o", exe)
    return int(run(exe))


def verify(work, candidate, aliases):
    writer_cases = verify_writers(work, candidate)
    slices = ROOT / "bootstrap/runtime_selfhost_slices.py"
    slice_oracle = run(sys.executable, "-B", slices)
    if not slice_oracle:
        raise ValueError("empty slice oracle")
    replacements = ROOT / "bootstrap/runtime_selfhost_replace.py"
    replace_oracle = run(sys.executable, "-B", replacements)
    if not replace_oracle:
        raise ValueError("empty replace oracle")
    sequences = ROOT / "bootstrap/runtime_selfhost_sequences.py"
    sequence_oracle = run(sys.executable, "-B", sequences)
    if not sequence_oracle:
        raise ValueError("empty sequence oracle")
    containers = ROOT / "bootstrap/runtime_selfhost_containers.py"
    container_oracle = run(sys.executable, "-B", containers)
    if not container_oracle:
        raise ValueError("empty container oracle")
    values = test_pairs()
    stdin, oracle = probe_vectors(values)
    hash_input, hash_oracle = hash_vectors()
    text_input, text_oracle = text_vectors()
    unicode_bytes = work / "unicode.bin"
    with unicode_bytes.open("wb") as stream:
        for start in range(0, 0x110000, 4096):
            stream.write("".join(chr(i) for i in range(start, start + 4096)
                                 if not 0xd800 <= i <= 0xdfff).encode("utf-8"))
    examples = [(0, 0), (-1, 63), (255, 8), (-65536, 3), (-(1 << 63), 2),
                ((1 << 63) - 1, 7), (12, -3), (-(1 << 63), -1), (36, 48)]
    caller = work / "caller.py"
    lines = (ROOT / "bootstrap/runtime_selfhost_calls.py").read_text().splitlines()
    lines += ["", "", "def show(value: int, other: int) -> None:",
             "    print(value.bit_length(), value.bit_count(), abs(value), value ** other, "
             "math.gcd(value, other), math.lcm(value, other))", "", ""]
    for a, b in examples:
        lines.append(f"show({literal(a)}, {literal(b)})")
    lines.extend(["check_hash()", "check_text()", "check_transforms()", "check_containers()", "check_math()"])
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
        text_result = run(exe, "--text", unicode_bytes, data=text_input)
        if text_result != text_oracle:
            for i, (got, want) in enumerate(zip(text_result.splitlines(), text_oracle.splitlines(), strict=True)):
                if got != want:
                    raise ValueError(f"{label} text row {i}: {got!r} != {want!r}")
            raise ValueError(f"{label}: text output format mismatch")
        actual = run(exe, data=stdin)
        if actual != oracle:
            for i, (got, want) in enumerate(zip(actual.splitlines(), oracle.splitlines(), strict=True)):
                if got != want:
                    raise ValueError(f"{label} ABI row {i}: {got!r} != {want!r}")
            raise ValueError(f"{label}: ABI output format mismatch")
        for opt in ("-O0", "-O2"):
            slice_exe = work / (label + opt + "-slices")
            run(COMPILER, "build", opt, "-o", slice_exe, slices, runtime=runtime)
            if run(slice_exe) != slice_oracle:
                raise ValueError(f"{label} {opt}: slice oracle mismatch")
            replace_exe = work / (label + opt + "-replace")
            run(COMPILER, "build", opt, "-o", replace_exe, replacements, runtime=runtime)
            if run(replace_exe) != replace_oracle:
                raise ValueError(f"{label} {opt}: replace/search oracle mismatch")
            seq_exe = work / (label + opt + "-sequences")
            run(COMPILER, "build", opt, "-o", seq_exe, sequences, runtime=runtime)
            if run(seq_exe) != sequence_oracle:
                raise ValueError(f"{label} {opt}: sequence oracle mismatch")
            cont_exe = work / (label + opt + "-containers")
            run(COMPILER, "build", opt, "-o", cont_exe, containers, runtime=runtime)
            if run(cont_exe) != container_oracle:
                raise ValueError(f"{label} {opt}: container oracle mismatch")
            program = work / (label + opt)
            run(COMPILER, "build", opt, "-o", program, caller, runtime=runtime)
            verify_calls(program, aliases, runtime == candidate)
            output = run(program)
            if runtime == REFERENCE:
                native_outputs[opt] = output
            if (not output.startswith(expected(examples)) or output != native_outputs[opt]
                    or output.count("factorial() not defined for negative values\n") != 2
                    or output.count("isqrt() argument must be nonnegative\n") != 2
                    or output.count("ord() expected a character, but string length differs\n") != 1
                    or not output.endswith("362880 3\n")):
                raise ValueError(f"{label} {opt}: native differential failed")
    return {"abi_inputs_per_runtime": len(values), "native_inputs_per_build": len(examples) + 12 + 24 + 11,
            "native_transform_inputs_per_build": 11,
            "guarded_writer_cases": writer_cases,
            "slice_oracle_cases_per_build": len(slice_oracle.splitlines()),
            "replace_search_cases_per_build": len(replace_oracle.splitlines()),
            "sequence_cases_per_build": len(sequence_oracle.splitlines()),
            "container_cases_per_build": len(container_oracle.splitlines()),
            "native_text_inputs_per_build": 24,
            "guarded_hash_cases_per_runtime": hash_input.count("\n"),
            "text_cases_per_runtime": text_input.count("\n"),
            "unicode_roundtrips_per_runtime": 0x110000 - 0x800,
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
              "byte_source": HASH_SOURCE, "hash_bridge": HASH_BRIDGE,
              "text_source": TEXT_SOURCE, "text_bridge": TEXT_BRIDGE,
              "container_source": CONTAINER_SOURCE, "container_bridge": CONTAINER_BRIDGE}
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
                  "kernels": [name for group in SOURCES.values() for name in group],
                  "sha256": {**hashes, "candidate": sha(candidate)}}
        pending = work / report.name
        pending.write_text(json.dumps(result, indent=2) + "\n")
        candidate.replace(OUT / "rt.o")
        pending.replace(report)
    print(f"Runtime pilot verified: {checks}; {report}")


if __name__ == "__main__":
    main()
