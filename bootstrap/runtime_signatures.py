"""Check generated ABI categories against active runtime prototypes and definitions."""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path


# Only ordinary named parameters and scalar/pointer results are in the catalog.
# Let cc expand macros and select platform branches before locating declarators.
# In particular, rt_core.c exports real RC functions hidden by inline macros.
_FUNCTION = re.compile(
    r"^(?:__attribute__\(\(\w+\)\)\s+)?(?:_Noreturn\s+|extern\s+)*"
    r"(\w+(?:[ \t]*\*+|[ \t]+))[ \t]*(pa_\w+)\s*\(([^();{}]*)\)\s*([;{])",
    re.MULTILINE,
)
_HEADER = '#define PA_RC_NO_INLINE\n#include "rt_internal.h"\n'


def _cc(runtime: Path, *args: str, source: str = "") -> str:
    # MinGW lacks POSIX sys/* headers by default; include win_shim to match CMake.
    shim = ["-I", "win_shim"] if sys.platform == "win32" else []
    try:
        result = subprocess.run(
            ["cc", "-std=gnu11", *shim, *args], cwd=runtime, input=source,
            capture_output=True, text=True, encoding="utf-8",
        )
    except OSError as error:
        raise ValueError(f"cannot check runtime prototypes: {error}") from error
    if result.returncode:
        raise ValueError(f"runtime prototype check: {result.stderr.strip()}")
    return result.stdout


def _category(t: str) -> str:
    if t.endswith("*"):
        return "p"
    if t in ("PaDynamic", "PaAnyPair"):
        return "d"
    if t in ("double", "float"):
        return "f"
    if t in ("int", "int32_t", "uint32_t", "int64_t", "uint64_t", "size_t", "uintptr_t"):
        return "i"
    if t == "void":
        return "v"
    raise ValueError(f"unsupported runtime type {t!r}")


def extract_signatures(root: Path) -> dict[str, tuple[str, str]]:
    """Return the intersection of header declarations and active C definitions."""
    runtime = root / "runtime"
    header = _cc(runtime, "-E", "-P", "-x", "c", "-", source=_HEADER)
    # An empty C11 argument list is not a prototype; only (void) specifies zero.
    declared = {
        name for _, name, args, end in _FUNCTION.findall(header) if end == ";" and args.strip()
    }
    units = sorted(path.name for path in runtime.glob("rt_*.c"))
    if not units:
        raise ValueError("no runtime C sources")
    definitions = _cc(runtime, "-E", "-P", *units)
    probe = [_HEADER]
    if "PaAnyPair" in header:
        probe.append(
            '_Static_assert(_Generic((PaAnyPair){0}, PaDynamic: 1, default: 0), "PaAnyPair");'
        )
    rows = {}

    def _collect(text: str, *, allow_override: bool) -> None:
        local: dict[str, tuple[str, str]] = {}
        for result, name, args, end in _FUNCTION.findall(text):
            if end != "{" or name not in declared:
                continue
            if name in local or (not allow_override and name in rows):
                raise ValueError(f"duplicate runtime definition: {name}")
            params = [] if args.strip() == "void" else args.split(",")
            types = [re.sub(r"\w+$", "", p.strip()).strip() for p in params]
            try:
                sig = _category(result.strip()), "".join(map(_category, types))
            except ValueError as error:
                raise ValueError(f"{name}: {error}") from error
            local[name] = sig
            rows[name] = sig
            # Compare the entire function pointer type, not just a call (which would
            # allow implicit conversions). This also checks pointer targets and arity.
            probe.append(
                f'_Static_assert(_Generic(&{name}, {result} (*)({args}): 1, default: 0), "{name}");'
            )

    _collect(definitions, allow_override=False)
    # Retired runtime units live in bootstrap/runtime_selfhost_*.c on Linux.
    if sys.platform != "win32":
        bridge_dir = root.resolve() / "bootstrap"
        bridges = sorted(
            str(path) for path in bridge_dir.glob("runtime_selfhost_*.c")
            if path.name not in ("runtime_selfhost_probe.c", "runtime_selfhost_write_probe.c")
        )
        if bridges:
            bridge_defs = _cc(runtime, "-E", "-P", "-I.", *bridges)
            _collect(bridge_defs, allow_override=True)
    # Functions retired into self-hosted runtime modules keep their public header
    # prototypes; use those declarations when no C definition remains.
    for result, name, args, end in _FUNCTION.findall(header):
        if end != ";" or name in rows or not args.strip():
            continue
        params = [] if args.strip() == "void" else args.split(",")
        types = [re.sub(r"\w+$", "", p.strip()).strip() for p in params]
        try:
            rows[name] = _category(result.strip()), "".join(map(_category, types))
        except ValueError:
            continue
    _cc(runtime, "-fsyntax-only", "-x", "c", "-", source="\n".join(probe))
    return rows


def check_signatures(root: Path, rows: dict[str, tuple[str, str]]) -> None:
    """Reject missing C symbols or a category/arity mismatch in any requested row."""
    actual = extract_signatures(root)
    errors = [
        f"{name}: catalog {expected!r}, runtime {actual.get(name)!r}"
        for name, expected in rows.items() if actual.get(name) != expected
    ]
    if errors:
        raise ValueError("runtime signature mismatch:\n" + "\n".join(errors))


def check_layout(root: Path, namespace: dict) -> None:
    """Compare compiler constants with the C layout, never execute a probe."""
    expressions = {
        "RT_ABI_VERSION": "PA_RUNTIME_ABI_VERSION",
        "RT_WORD_BYTES": "sizeof(uintptr_t)",
        "RT_MASK_BITS": "sizeof(uint64_t) * CHAR_BIT",
        "RT_FRAME_UNKNOWN": "PA_FRAME_UNKNOWN",
        "RT_FRAME_SCAN_ONLY": "PA_FRAME_SCAN_ONLY",
    }
    for field in "prev n scan_base scan_words scan_mask cfa slots".split():
        expressions["RT_FRAME_" + field.upper()] = f"offsetof(PyAdamasFrame, {field}) / sizeof(uintptr_t)"
    for name, ctype, fields in (
        ("RC", "PyAdamasRc", "next prev rc size kind marked young_idx"),
        ("STR", "PyAdamasStr", "pub len chash data"),
        ("LIST", "PyAdamasList", "len cap data elem_kind heap_bits bits_cap"),
        ("DYNAMIC", "PaDynamic", "v tag"),
    ):
        expressions[f"RT_{name}_BYTES"] = f"sizeof({ctype})"
        for field in fields.split():
            expressions[f"RT_{name}_{field.upper()}_OFFSET"] = f"offsetof({ctype}, {field})"
    probe = [_HEADER, "#include <limits.h>"]
    for key, expr in expressions.items():
        value = namespace.get(key)
        if type(value) is not int:
            raise ValueError(f"missing integer ABI constant {key}")
        probe.append(f'_Static_assert(({expr}) == {value}, "{key}");')
    _cc(root / "runtime", "-fsyntax-only", "-x", "c", "-", source="\n".join(probe))


def check_selfhost_names(root: Path) -> None:
    """Tie the self-hosted runtime bridges to their PyAdamas definitions.

    - every ``extern ... kernel_<name>(`` in bootstrap/runtime_selfhost_*.c must
      have a ``def <name>(`` in runtime/selfhost/*.py;
    - every ``"pa_*"`` name referenced by the bridge ABI tables must be declared
      by the C runtime/bridges or defined by a runtime/selfhost module.
    """
    kernel = re.compile(r"\bextern\b[^;\n]*\bkernel_(\w+)\s*\(")
    definition = re.compile(r"^def\s+(\w+)\s*\(", re.MULTILINE)
    defined: set[str] = set()
    known: set[str] = set()
    for path in sorted((root / "runtime/selfhost").glob("*.py")):
        text = path.read_text(encoding="utf-8", errors="replace")
        defined.update(definition.findall(text))
        known.update(re.findall(r"\b(pa_\w+)\b", text))
    known |= defined
    kernel_refs: dict[str, str] = {}
    for path in sorted((root / "bootstrap").glob("runtime_selfhost_*.c")):
        if path.name in ("runtime_selfhost_probe.c", "runtime_selfhost_write_probe.c"):
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        for name in kernel.findall(text):
            kernel_refs.setdefault(name, path.name)
    missing_kernel = sorted(name for name in kernel_refs if name not in defined)
    if missing_kernel:
        raise ValueError("selfhost kernel definitions missing: " + ", ".join(missing_kernel))
    patterns = ("runtime/*.h", "runtime/*.c", "runtime/*/*.c",
                "bootstrap/runtime_selfhost*.c")
    for pattern in patterns:
        for path in sorted(root.glob(pattern)):
            text = path.read_text(encoding="utf-8", errors="replace")
            known.update(re.findall(r"\b(pa_\w+)\b", text))
    # Private runtime globals are declared as ("pa_name", size) rows in the
    # module table (their _ptr aliases are what PyAdamas code references).
    module_text = (root / "bootstrap/runtime_selfhost_modules.py").read_text(encoding="utf-8")
    known.update(re.findall(r'\("(pa_\w+)",\s*\d+\)', module_text))
    missing_abi: set[str] = set()
    for rel in ("bootstrap/runtime_selfhost.py", "bootstrap/runtime_selfhost_modules.py"):
        text = (root / rel).read_text(encoding="utf-8")
        for name in re.findall(r'"(pa_\w+)"', text):
            # Trailing underscore marks a name prefix ("pa_math_" + member), not a symbol.
            if not name.endswith("_") and name not in known:
                missing_abi.add(name)
    if missing_abi:
        raise ValueError("selfhost ABI names without definition: " + ", ".join(sorted(missing_abi)))


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    root = Path(__file__).resolve().parents[1]
    if args == ["--selfhost"]:
        check_selfhost_names(root)
        print("selfhost runtime names: OK")
        return 0
    print("usage: runtime_signatures.py --selfhost", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
