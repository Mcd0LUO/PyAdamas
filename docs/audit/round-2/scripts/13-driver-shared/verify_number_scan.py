"""Round-2 audit 13: compare shared/number.py scanning with host CPython.

Loads number.py as a standalone module (it has no imports) and drives
number_scan() with a tiny cursor. CPython is used only as the semantic oracle.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(r"D:\code\py\PyAdamas")
# number.py evaluates its `Lexer` annotations at def time; the real Lexer is
# only used structurally by the functions under test, so a dummy is enough.
ns: dict = {"Lexer": type("Lexer", (), {})}
exec(compile((ROOT / "src/shared/number.py").read_text(encoding="utf-8"),
             str(ROOT / "src/shared/number.py"), "exec"), ns)
number = type("NumberShim", (), ns)


class Cursor:
    def __init__(self, text: str):
        self.text = text
        self.pos = 0
        self.tok_line = 1
        self.tok_col = 1

    def at_end(self) -> bool:
        return self.pos >= len(self.text)

    def peek_at(self, off: int) -> str:
        j = self.pos + off
        return self.text[j] if 0 <= j < len(self.text) else ""

    def advance(self) -> str:
        c = self.text[self.pos]
        self.pos += 1
        return c

    def sub(self, start: int, end: int) -> str:
        return self.text[start:end]

    def is_ident_char(self, c: str) -> bool:
        if not c:
            return False
        return c.isalpha() or c == "_" or ord(c) > 127


LITERALS = [
    "0x1.8p2",
    "0x1.0p2",
    "0x1p2",
    "0x1.8",
    "0x1P+2",
    "0o1.5",
    "0b101.1",
    "0x1_0.8p_2",  # underscores around exponent are not legal in CPython
    "00",
    "00_1",
    "0_00",
    "0x_1",
    "1_",
    "_1",
    "1__2",
]

print(f"{'literal':14} {'scan':42} remaining  cpython")
for lit in LITERALS:
    cur = Cursor(lit)
    try:
        base, clean, floating, imaginary = number.number_scan(cur, False)
        scanned = f"base={base} clean={clean!r} float={floating} img={imaginary}"
        err = ""
        try:
            compile(lit, "<cpython>", "eval")
            cpy = "accept"
        except SyntaxError as e:
            cpy = f"SyntaxError: {e.msg}"
    except Exception as e:  # noqa: BLE001 - audit output wants every failure
        scanned = f"RAISE {type(e).__name__}: {e}"
        cpy = ""
        try:
            compile(lit, "<cpython>", "eval")
        except SyntaxError as e:
            cpy = f"SyntaxError: {e.msg}"
    remaining = lit[cur.pos:]
    print(f"{lit:14} {scanned:42} {remaining!r:12} {cpy}")

# Concrete value check for the supported decimal-float path.
cur = Cursor("1.25e2")
print("\n1.25e2 ->", number.number_scan(cur, False), "value", float("1.25e2"))
