"""Resolve logical splice filenames without changing source identity or order."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"


def source_path(name, root=SRC):
    if name.startswith("asm"):
        group = "backend"
    elif name.startswith(("tc_", "typecheck")):
        group = "typecheck"
    elif name.startswith(("pa_compiler", "pc_")):
        group = "driver"
    elif name.startswith(("opt_", "ir_", "lower_")):
        group = name.split("_", 1)[0]
    elif name.startswith(("parser", "desugar", "lexer", "frontend")):
        group = "frontend"
    else:
        raise ValueError(f"unregistered compiler source: {name}")
    return str(Path(root) / group / name)
