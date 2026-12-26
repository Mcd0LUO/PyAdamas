# Decimal coverage: arithmetic, rounding, construction, formatting, f-string, context, error semantics
# Consolidated from 9 files: 403_decimal_arithmetic.py, 404_decimal_rounding.py, 405_decimal_errors.py, 412_decimal_ctor.py, 413_decimal_format_basic.py, 414_decimal_format_group.py, 415_decimal_errors.py, 416_decimal_fstring.py, 417_decimal_context.py
# Each section is wrapped in its own function to avoid name clashes across sections.

# -- from 403_decimal_arithmetic.py --
def _case_1() -> None:
    """stdlib/decimal.py: fixed-point triple representation, exact integer core arithmetic, string forms."""
    from decimal import Decimal, getcontext

    print(getcontext().prec, getcontext().rounding)

    # Representation: sign/coefficient/exponent (as_tuple sign is 0/1 as in CPython).
    for s in ["1", "1.0", "-0", "0.00", "1E+2", "1.2300", "-12.30", "000.00", "+1.5", ".5", "5.", "1e-7"]:
        d = Decimal(s)
        print(s, "->", str(d), repr(d), d.as_tuple()[0], d.as_tuple()[1], d.as_tuple()[2])

    # Arithmetic: add/sub align exponents, mul is integer mul, div is long division (exact quotient keeps ideal exponent).
    print(Decimal("1.20") + Decimal("2.3"), Decimal("1.20") - Decimal("2.30"))
    print(Decimal("1.20") * Decimal("2.3"), Decimal("9.99") * Decimal("9.99"))
    print(Decimal("1") / Decimal("8"), Decimal("1") / Decimal("2"), Decimal("10") / Decimal("4"),
          Decimal("10.0") / Decimal("2"), Decimal("1.00") / Decimal("2"))
    print(Decimal("1") / Decimal("7"), Decimal("100") / Decimal("3"), Decimal("1e10") / Decimal("3"))
    # Exact quotient still exceeds prec after stripping trailing zeros: rounding position must use post-strip digit count.
    print(Decimal("12345678901234567890123456789") / Decimal("1"))
    print(Decimal("12345678901234567890123456789") / Decimal("1.0"))
    print(Decimal("12345678901234567890123456789") / Decimal("10"))
    print(Decimal("999999999999999999999999999999") / Decimal("1"))
    print(Decimal("1234567890123456789012345678900") / Decimal("1"))

    # Exact integer core: results beyond i64 do not wrap; only beyond prec=28 is context rounding applied.
    print(Decimal("9223372036854775807") + Decimal("1"))
    print(Decimal("9223372036854775807") * Decimal("2"))
    print(Decimal("3037000500") * Decimal("3037000500"))
    print(Decimal("123456789012345678901234567890") + Decimal("987654321098765432109876543210"))
    print(Decimal("123456789012345678901234567890") * Decimal("987654321098765432109876543210"))
    print(Decimal("1267650600228229401496703205376") + Decimal("0"))

    # Comparison / numeric equality (1.0 == 1.00) / hash contract / dict.
    a = Decimal("1.50")
    b = Decimal("1.5")
    print(a == b, a != b, a < b, a <= b, a > b, a >= b, a.compare(b), hash(a) == hash(b))
    print(Decimal("0.00") == Decimal("-0"), Decimal("-0") < Decimal("0"),
          Decimal("1e40") > Decimal("9999999999999999999999999999999999999999"))
    d: dict[Decimal, int] = {}
    d[Decimal("1.0")] = 1
    d[Decimal("2.50")] = 2
    print(len(d), d[Decimal("1.00")], d[Decimal("2.5")])

    # Query methods.
    print(Decimal("-1.20").copy_abs(), Decimal("0.00").copy_negate(),
          Decimal("-0.00").copy_negate(), Decimal("-1.20").is_signed(),
          Decimal("0.00").is_zero(), Decimal("1E+2").adjusted(), Decimal("0.001").adjusted())
    print(-Decimal("1.20"), -Decimal("0.00"), abs(Decimal("-1.20")))
    print(bool(Decimal("0.00")), bool(Decimal("-0.1")))
    print(Decimal("0E+3"), Decimal("-0.00"), Decimal("1.5E+2"), Decimal("1.20E+2"))

# -- from 404_decimal_rounding.py --
def _case_2() -> None:
    """stdlib/decimal.py: default prec=28, ROUND_HALF_EVEN/ROUND_HALF_UP rounding boundaries."""
    from decimal import Decimal, getcontext, ROUND_HALF_EVEN, ROUND_HALF_UP, ROUND_DOWN, ROUND_UP

    ctx = getcontext()
    print(ctx.prec, ctx.rounding)

    # quantize: uses context rounding by default (HALF_EVEN, banker's rounding); explicit mode overrides.
    print(Decimal("2.5").quantize(Decimal("1")), Decimal("3.5").quantize(Decimal("1")),
          Decimal("0.5").quantize(Decimal("1")), Decimal("1.5").quantize(Decimal("1")))
    print(Decimal("2.675").quantize(Decimal("0.01")), Decimal("9.99").quantize(Decimal("0.1")),
          Decimal("9.95").quantize(Decimal("0.1")), Decimal("2.60").quantize(Decimal("0.1")))
    print(Decimal("-2.5").quantize(Decimal("1")), Decimal("-3.5").quantize(Decimal("1")),
          Decimal("-0.004").quantize(Decimal("0.01")))
    print(Decimal("2.5").quantize(Decimal("1"), rounding=ROUND_HALF_UP),
          Decimal("-2.5").quantize(Decimal("1"), rounding=ROUND_HALF_UP),
          Decimal("2.675").quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
    print(Decimal("-2.675").quantize(Decimal("0.01"), rounding=ROUND_DOWN),
          Decimal("2.671").quantize(Decimal("0.01"), rounding=ROUND_DOWN),
          Decimal("2.671").quantize(Decimal("0.01"), rounding=ROUND_UP),
          Decimal("-2.671").quantize(Decimal("0.01"), rounding=ROUND_UP))
    print(Decimal("123.456").quantize(Decimal("1e2")), Decimal("150").quantize(Decimal("1e2")),
          Decimal("250").quantize(Decimal("1e2")))

    # Context prec: add/sub/mul/div round uniformly by significant digits.
    ctx.prec = 5
    print(Decimal("1") / Decimal("7"), Decimal("2") / Decimal("3"), Decimal("1") / Decimal("8"))
    print(Decimal("1") + Decimal("23456"), Decimal("1") + Decimal("234567"),
          Decimal("99999") + Decimal("1"))
    print(Decimal("12345") * Decimal("9"), Decimal("1.2345") * Decimal("1.0001"))
    print(Decimal("1.23456") - Decimal("1.23455"), Decimal("100000") - Decimal("0.000001"))

    ctx.rounding = ROUND_HALF_UP
    print(Decimal("1.23455") + Decimal("0"), Decimal("1") / Decimal("8"), Decimal("1") / Decimal("6"))
    ctx.rounding = ROUND_DOWN
    print(Decimal("1.234567") + Decimal("0"), Decimal("1") / Decimal("6"),
          Decimal("-1.234567") + Decimal("0"))
    ctx.rounding = ROUND_UP
    print(Decimal("1.234561") + Decimal("0"), Decimal("1") / Decimal("6"),
          Decimal("-1.234561") + Decimal("0"))

    # prec=1 carry (999... -> 1E+n).
    ctx.prec = 1
    ctx.rounding = ROUND_HALF_EVEN
    print(Decimal("9.9") + Decimal("0"), Decimal("9.5") + Decimal("0"),
          Decimal("8.5") + Decimal("0"), Decimal("1") / Decimal("3"))
    ctx.prec = 28
    ctx.rounding = ROUND_HALF_EVEN
    print(Decimal("1") / Decimal("3"))

# -- from 405_decimal_errors.py --
def _case_3() -> None:
    """stdlib/decimal.py + fractions.py: division by zero, invalid input, quantize overflow."""
    from decimal import Decimal, getcontext
    from fractions import Fraction

    for bad in ["", "abc", "1.2.3", "1e", "--1", ".", "1e+", "0x10", "1e 2", "1..2"]:
        try:
            v = Decimal(bad)
            print("ok", bad, str(v))
        except Exception:
            print("bad", bad)

    for den in ["0", "0.00", "-0.0"]:
        try:
            v = Decimal("1") / Decimal(den)
            print("div", den, v)
        except ZeroDivisionError:
            print("div0", den)

    try:
        v = Decimal("0") / Decimal("0")
        print("zero/zero", v)
    except Exception:
        print("zero/zero caught")

    ctx = getcontext()
    ctx.prec = 3
    try:
        v = Decimal("1234.5").quantize(Decimal("1"))
        print("quant", v)
    except Exception:
        print("quantize overflow")
    ctx.prec = 5
    print("quant ok", Decimal("123.45").quantize(Decimal("0.01")),
          Decimal("12.345").quantize(Decimal("0.01")))
    ctx.prec = 28

    try:
        Fraction(1, 0)
    except ZeroDivisionError:
        print("fraction zero")
    try:
        Fraction(12193263113702179522496570642237463801111263526900, 0)
    except ZeroDivisionError:
        print("fraction zero big")
    print(Fraction(12193263113702179522496570642237463801111263526900, 4))

# -- from 412_decimal_ctor.py --
def _case_4() -> None:
    """stdlib/decimal.py: five constructor sources (str/int/big/float/Decimal) + two-argument form.

    float construction rule = "shortest repr then reparse", not CPython 3.14's exact binary expansion:
    Decimal(1.1) is 1.1, Decimal(3.0) is 3.0. NaN/Infinity are still unsupported but raise an explicit
    ValueError.
    """
    from decimal import Decimal, getcontext

    # str: as-is (including trailing zeros and exponent)
    for s in ["0", "-0", "1.20", "-12.30", "1E+2", "0.00", "1e-7", "000.00"]:
        d: Decimal = Decimal(s)
        print(s, "->", str(d), repr(d))

    # int / big: exact integer, not limited to i64
    print(Decimal(0), Decimal(7), Decimal(-7), Decimal(9223372036854775807))
    huge: big = 123456789012345678901234567890123456789
    print(Decimal(huge))
    cnt: int = 42
    print(Decimal(cnt), Decimal(-cnt))

    # Decimal: copy construction preserves sign/coefficient/exponent (including -0 and positive-exponent zero)
    for s in ["1.2300", "-0.00", "0E+3", "1E-1000", "123456789012345678901234567890"]:
        d = Decimal(s)
        c: Decimal = Decimal(d)
        print(s, str(c), c == d, c.as_tuple()[2] == d.as_tuple()[2])

    # float: shortest decimal representation (repr) then reparse; binary expansion is not used
    for f in [0.1, 1.5, -1.5, 0.0, -0.0, 3.0, 100.25]:
        print(str(Decimal(f)))

    # Float boundaries and wide dynamic range
    print(Decimal(1e16), Decimal(1e-7), Decimal(1e300), Decimal(5e-324))
    print(Decimal(0.3333333333333333), Decimal(123456789.123456))
    print(Decimal(1.7976931348623157e308), Decimal(2.2250738585072014e-308))
    print(Decimal(1e22), Decimal(1e23))

    # Intentionally differs from CPython: exact binary expansion vs shortest repr
    print("shortest", Decimal(1.1), Decimal(0.3), Decimal(1e-10))

    # Two-argument form: context is accepted for compatibility and ignored (including None and getcontext())
    print(Decimal("1.5", 0), Decimal("1.5", None), Decimal(3, getcontext()))
    ctx = getcontext()
    ctx.prec = 3
    print(Decimal("12345.6789", ctx), Decimal(1.234567, ctx))
    ctx.prec = 28

    # unknown static type can also be constructed (dynamic source)
    u: unknown = 2.5
    v: unknown = "9.75"
    w: unknown = 7
    print(Decimal(u), Decimal(v), Decimal(w))

    # Round trip: Decimal(str(x)) and Decimal(x) are numerically equal (float source)
    f2: float = 0.1 + 0.2
    print(Decimal(f2) == Decimal(str(f2)), str(Decimal(f2)))

# -- from 413_decimal_format_basic.py --
def _case_5() -> None:
    """stdlib/decimal.py: basic __format__ spectrum (empty spec/e/E/f/F/g/G/%/precision/sign/width/align/zero-pad).

    CPython Decimal formatting rounds by precision first, then lays out, unlike float's
    'g' rule; the rounding mode always comes from getcontext().rounding.
    """
    from decimal import Decimal, getcontext, ROUND_HALF_EVEN, ROUND_HALF_UP
    from decimal import ROUND_DOWN, ROUND_UP

    d: Decimal = Decimal("1234.5678")

    # Empty spec = 'G' (CPython 3.14 DefaultContext.capitals == 1), same shape as str()
    for s in ["", "G", "g"]:
        print(repr(s), repr(format(d, s)))
    for v in ["0", "-0", "0.00", "0E+3", "1E+20", "1E-20", "0.000123", "-0.000123", "1.5"]:
        x: Decimal = Decimal(v)
        print(v, repr(format(x, "")), str(x) == format(x, ""))

    # e / E: scientific notation, exponent not zero-padded
    print(format(d, "e"), format(d, "E"), format(Decimal("0.000123456"), "e"))
    print(format(Decimal("-1234.5678"), "e"), format(Decimal("5"), "e"), format(Decimal("0"), "e"))
    print(format(d, ".0e"), format(d, ".1e"), format(d, ".3e"), format(d, ".10e"))
    # Zero + precision: CPython's dotplace = 1 - precision (odd cases like 0.000e+3)
    print(format(Decimal("0"), ".3e"), format(Decimal("0.00"), ".3e"),
          format(Decimal("0E+3"), ".3e"), format(Decimal("-0"), ".3e"))

    # f / F: fixed-point, no exponent
    print(format(d, "f"), format(Decimal("1E+20"), "f"), format(Decimal("1E-20"), "f"))
    print(format(d, ".0f"), format(d, ".2f"), format(d, ".6f"))
    print(format(Decimal("0"), "f"), format(Decimal("0.00"), "f"), format(Decimal("0E+3"), "f"),
          format(Decimal("0E-5"), "f"))

    # g / G: use f when digits <= precision, else e; exponent threshold -6
    print(format(d, "g"), format(d, ".3g"), format(d, ".4g"), format(d, ".10g"))
    print(format(Decimal("0.000123456"), ".3g"), format(Decimal("12345678"), ".3g"))
    print(format(Decimal("1E+20"), "g"), format(Decimal("1E+20"), "g") == format(Decimal("1E+20"), ""))
    print(format(Decimal("0"), ".3g"), format(Decimal("0E+3"), ".3g"), format(Decimal("0E-5"), ".3g"))

    # %: multiply by 100 and append percent sign
    print(format(Decimal("1.5"), "%"), format(d, "%"), format(d, ".2%"),
          format(d, ".0%"), format(Decimal("0"), "%"), format(Decimal("-0.004"), ".1%"))

    # Sign: '-' (default) / '+' / space
    for sg in ["", "+", " "]:
        print(repr(sg), repr(format(d, sg + ".2f")), repr(format(Decimal("-1.5"), sg + ".2f")),
              repr(format(Decimal("0"), sg + ".2f")), repr(format(Decimal("-0"), sg + ".2f")))

    # Width / alignment / fill
    print(repr(format(d, "20")), repr(format(d, ">20")), repr(format(d, "<20")), repr(format(d, "^20")))
    print(repr(format(d, "*>20.2f")), repr(format(d, "*<20.2f")), repr(format(d, "-^20.2f")))
    print(repr(format(d, "=+20.2f")), repr(format(d, "+20.2f")), repr(format(Decimal("-1.5"), "010.2f")))
    print(repr(format(d, "3")), repr(format(d, "5.2f")), repr(format(d, "0")), repr(format(d, "00")))

    # Zero padding: combined with grouping/sign/percent
    print(repr(format(d, "020.4f")), repr(format(Decimal("-1.5"), "012.2f")))
    print(repr(format(d, "020,.2f")), repr(format(Decimal("-1234567.891"), "020,.2f")))
    print(repr(format(Decimal("1.5"), "012.2%")), repr(format(Decimal("-0.5"), "010.2%")))

    # Alternate form '#' (force decimal point) and 'z' (no sign on negative zero)
    print(repr(format(Decimal("5"), "#.0f")), repr(format(Decimal("5"), ".0f")),
          repr(format(Decimal("5"), "#")), repr(format(Decimal("0.00"), "#")))
    print(repr(format(Decimal("-0.00"), "z.1f")), repr(format(Decimal("-0.00"), ".1f")),
          repr(format(Decimal("-0.4"), "z.0f")), repr(format(Decimal("-0.4"), ".0f")))

    # Precision and context rounding interaction: rounding in the format spec follows getcontext().rounding
    ctx = getcontext()
    x: Decimal = Decimal("9.995")
    for mode in [ROUND_HALF_EVEN, ROUND_HALF_UP, ROUND_DOWN, ROUND_UP]:
        ctx.rounding = mode
        print(mode, format(x, ".2f"), format(x, ".3g"), format(x, ".2e"), format(x, ".1%"))
    ctx.rounding = ROUND_HALF_EVEN
    ctx.prec = 3
    print("prec3", format(d, ".2f"), format(d, ".6f"), format(d, "f"))
    ctx.prec = 28

    # Layout does not check prec (unlike quantize)
    print(format(Decimal("123456789012345678901234567890.5"), ".2f"))
    print(format(Decimal("1E+40"), ".2e"), format(Decimal("1E-40"), ".2e"))

# -- from 414_decimal_format_group.py --
def _case_6() -> None:
    """stdlib/decimal.py: __format__ grouping separators, fill/align matrix, fractional separators.

    ',' and '_' are thousands separators; ',' / '_' in precision group fractional digits (CPython mini-language
    frac_separators). When zero padding and grouping both apply, zero padding happens before grouping.
    """
    from decimal import Decimal

    v: Decimal = Decimal("1234567.891234")
    print(repr(format(v, ",")), repr(format(v, "_")), repr(format(v, ",f")), repr(format(v, "_f")))
    print(repr(format(v, ",.2f")), repr(format(v, "_.2f")), repr(format(v, ",e")), repr(format(v, ",g")))
    print(repr(format(v, ",%")), repr(format(v, ",.0%")), repr(format(v, "#,.0f")))
    print(repr(format(Decimal("-1234567.891234"), ",.2f")), repr(format(Decimal("-1234567.891234"), "_.2f")))

    # Fractional grouping: separators in precision insert every 3 digits
    print(repr(format(Decimal("1.23456789"), ".9_")), repr(format(Decimal("1.23456789"), ".9,")))
    print(repr(format(Decimal("1.23456789"), "._")), repr(format(Decimal("1.23456789"), ".6_")))
    print(repr(format(Decimal("0.000123456"), ".12_")),
          repr(format(Decimal("1234.5678"), ",.8_")))

    # Zero padding + grouping: padding happens before grouping (0,123,456 not 123,456...)
    print(repr(format(Decimal("123456"), "012,")), repr(format(Decimal("123456"), "015,")))
    print(repr(format(Decimal("123456.789"), "020,.3f")))
    print(repr(format(Decimal("123456"), "015_")), repr(format(Decimal("-123456"), "015,")))
    print(repr(format(Decimal("123"), "010,")), repr(format(Decimal("1"), "010,")))

    # Fill char + alignment matrix (multi-char width, '=' outside zero padding)
    for align in ["<", ">", "^", "="]:
        print(align, repr(format(v, "*" + align + "26,.2f")), repr(format(v, align + "26,.2f")))
    print(repr(format(v, "*<26")), repr(format(v, "*>26")), repr(format(v, "*^26")))
    print(repr(format(Decimal("-1.5"), "0=+12,.2f")), repr(format(Decimal("-1.5"), "=+12,.2f")))
    print(repr(format(Decimal("-0.004"), "012.2%")), repr(format(Decimal("0.5"), "012.2%")))

    # Short width (no padding), oversized values, precision greater than digit count
    print(repr(format(v, "1")), repr(format(v, "2")), repr(format(v, "0,")))
    print(repr(format(Decimal("1"), ".20f")), repr(format(Decimal("1.5"), ".20e")))
    print(repr(format(Decimal("123456789012345678901234567890"), ",")))
    print(repr(format(Decimal("123456789012345678901234567890.123"), ",.4f")))

    # Thousands separators apply only to the integer part; sign and percent are not grouped
    print(repr(format(Decimal("-1234.5"), ",.1f")), repr(format(Decimal("-1234.5"), "+,.1f")),
          repr(format(Decimal("-1234.5"), ",.1%")))

# -- from 415_decimal_errors.py --
def _case_7() -> None:
    """stdlib/decimal.py: invalid constructor input, invalid format specifiers, explicit rejection of NaN/Infinity.

    The expect block of this file was generated by running the pyadamas compiler and checked line by line against CPython 3.14:
    invalid specifiers (d/s/x/abc/*<0/^0.0f/...) and invalid literals also raise ValueError in CPython;
    'n' and NaN/Infinity are intentionally rejected deltas (CPython accepts
    'n' and NaN/Infinity). bool source matches CPython (True -> 1); None has the same
    representation as integer 0 in pyadamas's unknown domain and cannot be distinguished (recorded as a known difference).
    """
    from decimal import Decimal

    d: Decimal = Decimal("1234.5678")

    # Invalid format specifiers: all ValueError
    for s in ["d", "s", "x", "X", "o", "b", "c", "abc", "1.2.3", ".", "e5",
              "10.2z", "*<05", "<05", "*<0", "^0.0f", "+-5", "0,,", ",,",
              "5 5", "%10.2f", ".2x", "z z", "#z#", "1e2", "  ", "\t"]:
        try:
            print(repr(s), repr(format(d, s)))
        except ValueError:
            print(repr(s), "VE")

    # Valid but rare specs: make sure they are not rejected
    for s in ["", "#", "z", "0", ",", "_", "=5", "0=5", "05", "-", "+", "z#0,.0f"]:
        try:
            print(repr(s), repr(format(d, s)))
        except ValueError:
            print(repr(s), "UNEXPECTED VE")

    # 'n' depends on locale: explicitly rejected rather than giving possibly wrong results outside C locale
    for s in ["n", ".2n", ",n", "10n"]:
        try:
            print(repr(s), repr(format(d, s)))
        except ValueError:
            print(repr(s), "n rejected")

    # NaN / Infinity: both string and float sources must be ValueError (not silent 0)
    for src in ["nan", "NaN", "-nan", "sNaN", "inf", "Inf", "Infinity", "-Inf",
                "infinity", "nan(1)"]:
        try:
            print(src, Decimal(src))
        except ValueError:
            print(src, "VE")
    for f in [float("nan"), float("inf"), float("-inf")]:
        try:
            print(f, Decimal(f))
        except ValueError:
            print("float nan/inf VE")

    # Other invalid literals
    for bad in ["", "abc", "1.2.3", "1e", "--1", ".", "1e+", "0x10", "1e 2", "1..2",
                " 1", "1 ", "1_0", "1.5d", "True", "None"]:
        try:
            print("bad", repr(bad), str(Decimal(bad)))
        except ValueError:
            print("bad", repr(bad), "VE")

    # bool source: matches CPython (True -> 1, False -> 0).
    print(Decimal(True), Decimal(False), Decimal(True) == Decimal(1))
    # None source: matches CPython by raising TypeError (None in the dynamic domain is a singleton box,
    # no longer shaped like integer 0).
    try:
        print(Decimal(None))
    except TypeError:
        print("None TE")

    # float construction never silently yields NaN: even when passed through unknown
    u: unknown = float("nan")
    try:
        print(Decimal(u))
    except ValueError:
        print("unknown nan VE")

# -- from 416_decimal_fstring.py --
def _case_8() -> None:
    """stdlib/decimal.py: Decimal in f-strings (empty spec + pure width/align/fill).

    Note (compiler defect, not fixed here): when a class instance has __format__, lower_joined
    first calls __format__(spec), then applies the same spec again to the result as str. Pure
    width/fill/align specs are idempotent because the result is already wide enough, so the f-strings below match
    format() exactly; f-strings with precision (.2f), grouping (,), sign (+), '=' alignment, or '0'
    fill get the spec applied twice and may even be rejected by str formatting (ValueError); use
    format(x, spec) for those.
    """
    from decimal import Decimal

    d: Decimal = Decimal("1234.5678")
    n: Decimal = Decimal("-1234.5678")

    print(f"{d}", f"{n}")
    print(repr(f"{d:>16}"), repr(format(d, ">16")))
    print(repr(f"{n:>16}"), repr(format(n, ">16")))
    print(repr(f"{d:<16}"), repr(format(d, "<16")))
    print(repr(f"{d:^16}"), repr(format(d, "^16")))
    print(repr(f"{d:*^16}"), repr(format(d, "*^16")))
    print(repr(f"{d:*<16}"), repr(format(d, "*<16")))
    print(repr(f"{d:16}"), repr(format(d, "16")))
    print(repr(f"{d:^3}"), repr(format(d, "^3")))
    print(f"[{d}]", f"[{n}]")

    # Specs with precision/grouping/sign: format() works; f-strings are affected by the defect above.
    # e.g. f"{d:.0f}" raises ValueError: Invalid format specifier for str in pyadamas
    # (__format__ already yields "1235", and str formatting rejects .0f), so only format is used here.
    print(repr(format(d, ".0f")), repr(format(d, ",.2f")), repr(format(d, "+.2f")),
          repr(format(d, "020,.2f")))

# -- from 417_decimal_context.py --
def _case_9() -> None:
    # Decimal context (localcontext / setcontext / getcontext / Context.copy /
    # create_decimal). CPython 3.14 rule: the context argument to construction does not round by prec,
    # only Context.create_decimal does.
    from decimal import (Decimal, Context, getcontext, setcontext, localcontext,
                         ROUND_DOWN, ROUND_HALF_UP)

    print(getcontext().prec, getcontext().rounding)

    c = Context(4)
    print(c.create_decimal("1.23456789"))
    print(c.create_decimal(123456))
    print(Decimal("1.23456789", c))

    w = Context(3, ROUND_HALF_UP)
    cc = w.copy()
    print(cc.prec, cc.rounding)

    with localcontext() as lc:
        lc.prec = 5
        print(Decimal("1") / Decimal("3"))
    print(getcontext().prec)

    with localcontext(Context(3, ROUND_DOWN)):
        print(Decimal("123456") + Decimal("0"))
    print(Decimal("123456") + Decimal("0"))

    setcontext(Context(6, ROUND_DOWN))
    print(Decimal("1") / Decimal("3"))
    print(getcontext().prec)

    # The context must be restored on the exception path too
    try:
        with localcontext(Context(2, ROUND_DOWN)):
            print(Decimal("12345") + Decimal("0"))
            raise ValueError("boom")
    except ValueError:
        print("caught")
    print(Decimal("12345") + Decimal("0"))

_case_1()
_case_2()
_case_3()
_case_4()
_case_5()
_case_6()
_case_7()
_case_8()
_case_9()

# --- expect ---
# 28 ROUND_HALF_EVEN
# 1 -> 1 Decimal('1') 0 (1,) 0
# 1.0 -> 1.0 Decimal('1.0') 0 (1, 0) -1
# -0 -> -0 Decimal('-0') 1 (0,) 0
# 0.00 -> 0.00 Decimal('0.00') 0 (0,) -2
# 1E+2 -> 1E+2 Decimal('1E+2') 0 (1,) 2
# 1.2300 -> 1.2300 Decimal('1.2300') 0 (1, 2, 3, 0, 0) -4
# -12.30 -> -12.30 Decimal('-12.30') 1 (1, 2, 3, 0) -2
# 000.00 -> 0.00 Decimal('0.00') 0 (0,) -2
# +1.5 -> 1.5 Decimal('1.5') 0 (1, 5) -1
# .5 -> 0.5 Decimal('0.5') 0 (5,) -1
# 5. -> 5 Decimal('5') 0 (5,) 0
# 1e-7 -> 1E-7 Decimal('1E-7') 0 (1,) -7
# 3.50 -1.10
# 2.760 99.8001
# 0.125 0.5 2.5 5.0 0.50
# 0.1428571428571428571428571429 33.33333333333333333333333333 3333333333.333333333333333333
# 1.234567890123456789012345679E+28
# 1.234567890123456789012345679E+28
# 1234567890123456789012345679
# 1.000000000000000000000000000E+30
# 1.234567890123456789012345679E+30
# 9223372036854775808
# 18446744073709551614
# 9223372037000250000
# 1.111111110111111111011111111E+30
# 1.219326311370217952261850327E+59
# 1.267650600228229401496703205E+30
# True False False True False True 0 True
# True False True
# 2 1 2
# 1.20 -0.00 0.00 True True 2 -3
# -1.20 0.00 1.20
# False True
# 0E+3 -0.00 1.5E+2 120
# 28 ROUND_HALF_EVEN
# 2 4 0 2
# 2.68 10.0 10.0 2.6
# -2 -4 -0.00
# 3 -3 2.68
# -2.67 2.67 2.68 -2.68
# 1E+2 2E+2 2E+2
# 0.14286 0.66667 0.125
# 23457 2.3457E+5 1.0000E+5
# 1.1110E+5 1.2346
# 0.00001 1.0000E+5
# 1.2346 0.125 0.16667
# 1.2345 0.16666 -1.2345
# 1.2346 0.16667 -1.2346
# 1E+1 1E+1 8 0.3
# 0.3333333333333333333333333333
# bad 
# bad abc
# bad 1.2.3
# bad 1e
# bad --1
# bad .
# bad 1e+
# bad 0x10
# bad 1e 2
# bad 1..2
# div0 0
# div0 0.00
# div0 -0.0
# zero/zero caught
# quantize overflow
# quant ok 123.45 12.34
# fraction zero
# fraction zero big
# 3048315778425544880624142660559365950277815881725
# 0 -> 0 Decimal('0')
# -0 -> -0 Decimal('-0')
# 1.20 -> 1.20 Decimal('1.20')
# -12.30 -> -12.30 Decimal('-12.30')
# 1E+2 -> 1E+2 Decimal('1E+2')
# 0.00 -> 0.00 Decimal('0.00')
# 1e-7 -> 1E-7 Decimal('1E-7')
# 000.00 -> 0.00 Decimal('0.00')
# 0 7 -7 9223372036854775807
# 123456789012345678901234567890123456789
# 42 -42
# 1.2300 1.2300 True True
# -0.00 -0.00 True True
# 0E+3 0E+3 True True
# 1E-1000 1E-1000 True True
# 123456789012345678901234567890 123456789012345678901234567890 True True
# 0.1
# 1.5
# -1.5
# 0.0
# -0.0
# 3.0
# 100.25
# 1E+16 1E-7 1E+300 5E-324
# 0.3333333333333333 123456789.123456
# 1.7976931348623157E+308 2.2250738585072014E-308
# 1E+22 1E+23
# shortest 1.1 0.3 1E-10
# 1.5 1.5 3
# 12345.6789 1.234567
# 2.5 9.75 7
# True 0.30000000000000004
# '' '1234.5678'
# 'G' '1234.5678'
# 'g' '1234.5678'
# 0 '0' True
# -0 '-0' True
# 0.00 '0.00' True
# 0E+3 '0E+3' True
# 1E+20 '1E+20' True
# 1E-20 '1E-20' True
# 0.000123 '0.000123' True
# -0.000123 '-0.000123' True
# 1.5 '1.5' True
# 1.2345678e+3 1.2345678E+3 1.23456e-4
# -1.2345678e+3 5e+0 0e+0
# 1e+3 1.2e+3 1.235e+3 1.2345678000e+3
# 0.000e+3 0.000e+1 0.000e+6 -0.000e+3
# 1234.5678 100000000000000000000 0.00000000000000000001
# 1235 1234.57 1234.567800
# 0 0.00 0 0.00000
# 1234.5678 1.23e+3 1235 1234.5678
# 0.000123 1.23e+7
# 1e+20 False
# 0 0e+3 0.00000
# 150% 123456.78% 123456.78% 123457% 0% -0.4%
# '' '1234.57' '-1.50' '0.00' '-0.00'
# '+' '+1234.57' '-1.50' '+0.00' '-0.00'
# ' ' ' 1234.57' '-1.50' ' 0.00' '-0.00'
# '           1234.5678' '           1234.5678' '1234.5678           ' '     1234.5678      '
# '*************1234.57' '1234.57*************' '------1234.57-------'
# '+            1234.57' '            +1234.57' '-000001.50'
# '1234.5678' '1234.57' '1234.5678' '1234.5678'
# '000000000001234.5678' '-00000001.50'
# '0,000,000,001,234.57' '-0,000,001,234,567.89'
# '00000150.00%' '-00050.00%'
# '5.' '5' '5.' '0.00'
# '0.0' '-0.0' '0' '-0'
# ROUND_HALF_EVEN 10.00 10.0 1.00e+1 999.5%
# ROUND_HALF_UP 10.00 10.0 1.00e+1 999.5%
# ROUND_DOWN 9.99 9.99 9.99e+0 999.5%
# ROUND_UP 10.00 10.0 1.00e+1 999.5%
# prec3 1234.57 1234.567800 1234.5678
# 123456789012345678901234567890.50
# 1.00e+40 1.00e-40
# '1,234,567.891234' '1_234_567.891234' '1,234,567.891234' '1_234_567.891234'
# '1,234,567.89' '1_234_567.89' '1.234567891234e+6' '1,234,567.891234'
# '123,456,789.1234%' '123,456,789%' '1,234,568.'
# '-1,234,567.89' '-1_234_567.89'
# '1.234_567_89' '1.234,567,89'
# '1.234_567_89' '1.234_57'
# '0.000_123_456' '1,234.567_8'
# '0,000,123,456' '000,000,123,456'
# '0,000,000,123,456.789'
# '000_000_123_456' '-00,000,123,456'
# '00,000,123' '00,000,001'
# < '1,234,567.89**************' '1,234,567.89              '
# > '**************1,234,567.89' '              1,234,567.89'
# ^ '*******1,234,567.89*******' '       1,234,567.89       '
# = '**************1,234,567.89' '              1,234,567.89'
# '1234567.891234************' '************1234567.891234' '******1234567.891234******'
# '-00000001.50' '-       1.50'
# '-0000000.40%' '00000050.00%'
# '1234567.891234' '1234567.891234' '1,234,567.891234'
# '1.00000000000000000000' '1.50000000000000000000e+0'
# '123,456,789,012,345,678,901,234,567,890'
# '123,456,789,012,345,678,901,234,567,890.1230'
# '-1,234.5' '-1,234.5' '-123,450.0%'
# 'd' VE
# 's' VE
# 'x' VE
# 'X' VE
# 'o' VE
# 'b' VE
# 'c' VE
# 'abc' VE
# '1.2.3' VE
# '.' VE
# 'e5' VE
# '10.2z' VE
# '*<05' VE
# '<05' VE
# '*<0' VE
# '^0.0f' VE
# '+-5' VE
# '0,,' VE
# ',,' VE
# '5 5' VE
# '%10.2f' VE
# '.2x' VE
# 'z z' VE
# '#z#' VE
# '1e2' VE
# '  ' VE
# '\t' VE
# '' '1234.5678'
# '#' '1234.5678'
# 'z' '1234.5678'
# '0' '1234.5678'
# ',' '1,234.5678'
# '_' '1_234.5678'
# '=5' '1234.5678'
# '0=5' '1234.5678'
# '05' '1234.5678'
# '-' '1234.5678'
# '+' '+1234.5678'
# 'z#0,.0f' '1,235.'
# 'n' n rejected
# '.2n' n rejected
# ',n' n rejected
# '10n' n rejected
# nan VE
# NaN VE
# -nan VE
# sNaN VE
# inf VE
# Inf VE
# Infinity VE
# -Inf VE
# infinity VE
# nan(1) VE
# float nan/inf VE
# float nan/inf VE
# float nan/inf VE
# bad '' VE
# bad 'abc' VE
# bad '1.2.3' VE
# bad '1e' VE
# bad '--1' VE
# bad '.' VE
# bad '1e+' VE
# bad '0x10' VE
# bad '1e 2' VE
# bad '1..2' VE
# bad ' 1' VE
# bad '1 ' VE
# bad '1_0' VE
# bad '1.5d' VE
# bad 'True' VE
# bad 'None' VE
# 1 0 True
# None TE
# unknown nan VE
# 1234.5678 -1234.5678
# '       1234.5678' '       1234.5678'
# '      -1234.5678' '      -1234.5678'
# '1234.5678       ' '1234.5678       '
# '   1234.5678    ' '   1234.5678    '
# '***1234.5678****' '***1234.5678****'
# '1234.5678*******' '1234.5678*******'
# '       1234.5678' '       1234.5678'
# '1234.5678' '1234.5678'
# [1234.5678] [-1234.5678]
# '1235' '1,234.57' '+1234.57' '0,000,000,001,234.57'
# 28 ROUND_HALF_EVEN
# 1.235
# 1.235E+5
# 1.23456789
# 3 ROUND_HALF_UP
# 0.33333
# 28
# 1.23E+5
# 123456
# 0.333333
# 6
# 1.2E+4
# caught
# 12345
