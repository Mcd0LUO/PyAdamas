# Implicit conversion for Optional types: both the source side and the **target side** must unwrap before numeric/heap conversion.
#
# Defect: `assignable` had a 'reverse relaxation' (using Optional[T] as T does not error),
# but lowering's `coerce()` still received the Optional static type and hit no concrete branch ->
# passthrough, zero conversion. Both directions were missing:
#   source side: `o: int|None = 3; x: float = o` -> int bit pattern lands in a float slot (1.5e-323)
#   target side: `x: float|None = 1` -> likewise 5e-324
# More severe for heap types: `x: big|None = 3` / `x: complex|None = 2` store a bare integer as an object
# pointer in a heap-type slot and print dereferences it -> SIGSEGV (crashed in all three tiers).
#
# Comparison: python3 tests/run/optional_numeric_convert.py matches byte-for-byte.


def take_float(x: float) -> float:
    return x * 2.0


def take_big(x: big) -> str:
    return str(x)


def main() -> None:
    # Source side Optional[int] -> float parameter
    o: int | None = 3
    print('src->arg', take_float(o))

    # Source side Optional[int] -> float variable
    x: float = o
    print('src->var', x)

    # Target side Optional[float] <- int
    y: float | None = 1
    print('tgt-opt', y)

    # Target side Optional[big] <- int (segfaulted before the fix)
    z: big | None = 3
    print('tgt-big', z)
    print('tgt-big-arg', take_big(z))

    # Target side Optional[complex] <- int (segfaulted before the fix)
    c: complex | None = 2
    print('tgt-complex', c)

    # Assigning None stays legal (must not be caught by the unwrap logic)
    n: float | None = None
    print('none-ok', n is None)


main()

# --- expect ---
# src->arg 6.0
# src->var 3.0
# tgt-opt 1.0
# tgt-big 3
# tgt-big-arg 3
# tgt-complex (2+0j)
# none-ok True
