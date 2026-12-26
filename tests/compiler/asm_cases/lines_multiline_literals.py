# line number metadata for multi-line expressions (stage0 tags each element with its token's line).
# const/unary/list.new line numbers for multi-line list/tuple literals must match byte for byte.
vals = [0, 1, -1, 7,
        -7, 10, -10, 12345]
s = 0
for v in vals:
    s = s + v
print(s)


def diag() -> list[float]:
    ident: list[float] = [1.0, 0.0,
                          0.0, 1.0]
    return ident


print(diag())
