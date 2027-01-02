# expect: unsupported: unknown name VALU
# pya-lsp gap 4: undefined names in module-level statements must also be reported in check.
# Previously only function bodies were checked (tests/fail/f09); top-level typos surfaced at build.
VALUE: int = 1
print(VALU)
