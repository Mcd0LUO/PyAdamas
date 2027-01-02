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
    "parser_methods2.py": "expr.py",
    "parser_main.py": "parser_main.py",
    "asm_o2_ra2.py": "o2_ra_linear.py",
    "asm_o2_vec2.py": "o2_vec_stream.py",
    "asm_o2_vec3.py": "o2_vec_group.py",
    "lower_base_a.py": "coerce.py",
    "lower_builtin2.py": "builtin_core.py",
    "lower_builtin2_a.py": "builtin_iter.py",
    "lower_builtin3.py": "builtin_reflect.py",
    "lower_call_a.py": "call_names.py",
    "lower_call_b.py": "call_defaults.py",
    "lower_call_c.py": "call_targets.py",
    "lower_call2.py": "call_bind.py",
    "lower_decl_a.py": "class_attrs.py",
    "lower_expr_a.py": "struct_ptr.py",
    "lower_expr2.py": "dataclass_hooks.py",
    "lower_ir_a.py": "annotations.py",
    "lower_mod_a.py": "class_emit.py",
    "lower_mod2.py": "module_pipeline.py",
    "lower_native_a.py": "regex_deque.py",
    "lower_native2.py": "stdlib_calls.py",
    "lower_op_a.py": "compare_ops.py",
    "lower_op_method_a.py": "bound_methods.py",
    "lower_pymod_a.py": "pymod_functools.py",
    "lower_stmt_a.py": "control_flow.py",
    "lower_stmt2.py": "raise_unwind.py",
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
