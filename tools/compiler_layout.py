"""Resolve logical splice filenames without changing source identity or order."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"


# The splice manifest and historical split proofs use stable logical IDs.
# Files on disk are already namespaced by their directory. Avoid keywords
# and names that would shadow stdlib modules on a direct script path.
_PREFIX = {"backend": "asm_", "driver": "pc_", "frontend": "parser_",
           "typecheck": "tc_", "ir": "ir_", "lower": "lower_", "opt": "opt_", "shared": "shared_"}
_FILENAME = {
    "pa_compiler.py": "compiler.py",
    "opt_and.py": "and_chain.py",
    "lower_async.py": "async_ops.py",
    "lower_async2.py": "async_calls.py",
    "lower_gen2.py": "generator_frames.py",
    "lower_infer2.py": "container_inference.py",
    "lower_assert.py": "assertions.py",
    "lower_import.py": "imports.py",
    "lower_raise.py": "raises.py",
    "lower_with.py": "with_stmt.py",
    "lower_enum.py": "enums.py",
    "lower_json.py": "json_calls.py",
    "lower_subprocess.py": "process_calls.py",
    "lower_io.py": "io_calls.py",
    "lower_print.py": "print_call.py",
    "lower_set.py": "sets.py",
    "lower_stmt_z.py": "bindings.py",
    "desugar_class.py": "class_desugar.py",
    "parser_methods2.py": "parser_methods2.py",
    "parser_main.py": "parser_main.py",
}


def source_path(name, root=SRC):
    if name.startswith("asm"):
        group = "backend"
    elif name.startswith(("tc_", "typecheck")):
        group = "typecheck"
    elif name.startswith(("pa_compiler", "pc_")):
        group = "driver"
    elif name.startswith(("opt_", "ir_", "lower_", "shared_")):
        group = name.split("_", 1)[0]
    elif name.startswith(("parser", "desugar", "lexer", "frontend")):
        group = "frontend"
    else:
        raise ValueError(f"unregistered compiler source: {name}")
    filename = _FILENAME.get(name, name.removeprefix(_PREFIX[group]))
    return str(Path(root) / group / filename)
