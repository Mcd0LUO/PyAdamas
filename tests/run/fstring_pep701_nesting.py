# f-strings: PEP 701 and escape semantics
#
# CPython 3.11 only accepts the old rules, so this file cannot be compared with cp3.11;
# it is written to PEP 701: outer quotes may be reused inside expressions and f-strings can nest.

name = "world"
width = 8
value = 3.14159

basic = f"hello {name}"
nested_quotes = f"outer {"inner"} tail"          # PEP 701: same-quote nesting
nested_fstring = f"level1 {f"level2 {name}"}"
self_doc = f"{width=}"                            # f"{x=}"
self_doc_spec = f"{value=:.2f}"
spec_nested = f"{value:{width}.{width // 4}f}"     # Nested replacement inside a format spec
spec_literal = f"{name:>{width}}"
conv = f"{name!r:>10}"
braces = f"{{literal}} {name}"
multiline = f"""first {name}
second {width + 1}"""

# raw f-string: backslashes in literal parts stay literal; replacement parts evaluate normally
raw_f = rf"path\n{name}\t"
plain_f = f"path\n{name}\t"

# Backslashes inside replacement expressions (allowed by PEP 701)
escaped_in_expr = f"{'a' + 'b'}\n"

print(basic, nested_quotes, nested_fstring, self_doc, self_doc_spec)
print(spec_nested, spec_literal, conv, braces, multiline)
print(raw_f, plain_f, escaped_in_expr)

# --- expect ---
# hello world outer inner tail level1 level2 world width=8 value=3.14
#     3.14    world    'world' {literal} world first world
# second 9
# path\nworld\t path
# world	 ab
# 
