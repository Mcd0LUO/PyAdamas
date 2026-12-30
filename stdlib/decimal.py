"""Fixed-point decimal arithmetic with an exact big-integer core.

## Representation

`Decimal` is the triple `(sign, coefficient, exponent)` holding the value

    value = (-1) ** sign * coefficient * 10 ** exponent

- `sign` is 0 or 1 (1 also covers -0, matching the sign of CPython as_tuple()).
- `coefficient` is a non-negative **big** (arbitrary-precision) integer without
  leading zeros; zero has coefficient 0.
- `exponent` is the int (i64) base-10 exponent.

Trailing zeros are significant: Decimal("1.20") stores coefficient=120 and
exponent=-2, so it equals Decimal("1.2") in value but differs as a string (as in
CPython). Every operation computes exactly on big integers first and only then
rounds to the context precision, so intermediate results never wrap.

## Context and precision

- getcontext() returns the module-level context with `prec` (significant digits,
  default **28**) and `rounding` (default **ROUND_HALF_EVEN**); assigning
  `getcontext().prec = 10` affects every later operation.
- Rounding modes are strings with CPython's names and values: ROUND_HALF_EVEN
  (default, half to even), ROUND_HALF_UP (half away from zero), ROUND_DOWN
  (toward zero) and ROUND_UP (away from zero).
- + - * / round to `prec` the way CPython does: addition aligns exponents and
  adds exactly, multiplication multiplies coefficients and adds exponents,
  division long-divides with correct rounding to `prec` digits and keeps the
  CPython "ideal exponent" for exact quotients (10.0/2 == 5.0, 1.00/2 == 0.50,
  10/4 == 2.5).
- quantize(exp, rounding="") rescales to a fixed exponent taken from the
  exponent of the Decimal argument (Decimal("0.01") -> -2, Decimal("1e2") -> 2).

## Construction

All five sources are first reduced to ASCII decimal text via `str(value)` and
then parsed by the same path:

| source | text | result |
|---|---|---|
| str | the literal (strict ASCII decimal) | parsed as written |
| int / big | decimal expansion | exact |
| float | shortest repr | Decimal(repr(x)) (**not** a binary expansion) |
| Decimal | `__str__` (lossless round trip) | identical |

The second argument of `Decimal(value, context)` exists only for compatibility:
any value is accepted and **ignored**, because there is a single module-level
context and the constructor never applies context rounding. A third argument is
a compile-time error. bool follows CPython (True -> 1, False -> 0) and **None
raises TypeError** as in CPython.

## Formatting

`__format__` matches CPython 3.14 `decimal.__format__` (`_pydecimal` and the C
`_decimal` were measured byte-identical): parse the spec, round by precision,
place the decimal point, then group, sign and pad.

- Supported: the empty spec (equivalent to 'G', since DefaultContext.capitals is
  1 in 3.14), types `e E f F g G %`, precision `.N` with `,`/`_` fraction
  grouping, signs `+`/`-`/space, width, fill and alignment `</>/^/=`, zero
  padding `0`, thousands separators `,` and `_`, alternate form `#` (force the
  point) and `z` (no sign on negative zero).
- Rounding: 'e/E' rounds to `precision+1` **significant digits**; 'f/F/%'
  **rescales** to `-precision` places; 'g/G' rounds to significant digits only
  when the digit count exceeds the precision. The rounding mode always comes
  from `getcontext().rounding` (CPython likewise ignores an implicit mode in the
  spec), and these paths never check `prec` (unlike `quantize`).
- Rejected with `ValueError("invalid format string")`, the same message as the
  C implementation: any invalid specifier (extra characters, `0` combined with
  fill/align, non-format characters), unknown types (`d s x o b c`), and a `.`
  without digits or a separator.
- 'n' is rejected on its own because it depends on locale thousands_sep and
  decimal_point and there is no locale module: failing loudly beats printing a
  wrong result for a non-C locale.

## Deliberate gaps (no pretence of full CPython compatibility)

- One module-level context only: no thread-local context, and no traps, signals,
  flags, Emin, Emax, subnormal or underflow handling. Exponents are never range
  checked and no Inexact/Rounded flag is ever set.
- No NaN, sNaN, Infinity or -Infinity: such text raises ValueError (the message
  says they are unsupported) instead of silently becoming 0.
- float construction goes through the shortest decimal text, i.e. it equals
  Decimal(repr(x)) and not the exact binary expansion of CPython 3.14.
  Decimal(1.1) is therefore 1.1 (CPython yields
  1.100000000000000088817841970012523233890533447265625) and Decimal(3.0) keeps
  the trailing .0 rather than becoming 3.
- The constructor never applies context rounding: CPython rounds Decimal(float)
  to context.prec, while this implementation always takes the repr text exactly.
- Mixed arithmetic and comparison with int/big are supported (converted to
  Decimal) and `**` takes an integer exponent; unary plus, `__int__`/`__float__`
  and normalize/to_integral/to_integral_exact/as_integer_ratio/max/min/copy_sign
  are present. Mixed arithmetic with float (the compiler's operator path has a
  boxing defect for floats across modules), `//`, `%`, round() and math
  functions are missing.
- `as_tuple()` returns a plain tuple rather than a DecimalTuple named tuple, and
  `compare()` returns the int -1/0/1 rather than a Decimal.
- An f-string with a format spec still applies the format a second time to class
  instances: `lower_joined` calls `__format__` and then runs the result through
  `FmtStr` as a str. Width/alignment-only specs are idempotent because the text
  is already wide enough, while specs with precision, grouping or sign are
  applied twice or fail. That is a compiler defect outside this module;
  `format(x, spec)` and `f"{x}"` (empty spec) are both correct.
- String parsing is strict ASCII decimal: no surrounding whitespace, no
  underscores and no Unicode digits (CPython tolerates the first two), and no
  exponent bounds (CPython has Emax/Emin), so an extreme exponent really does
  allocate a huge integer. `prec` is not validated (CPython rejects values below
  1); an unknown rounding mode raises ValueError (CPython rejects it too).
- The exception hierarchy is flat: division by zero raises ZeroDivisionError and
  invalid literals or invalid operations (for example a quantize result wider
  than `prec`) raise ValueError; there are no decimal.DecimalException
  subclasses.
"""

# Rounding mode constants: strings like CPython, so they compare and pass through.
ROUND_HALF_EVEN: str = "ROUND_HALF_EVEN"
ROUND_HALF_UP: str = "ROUND_HALF_UP"
ROUND_DOWN: str = "ROUND_DOWN"
ROUND_UP: str = "ROUND_UP"


class Context:
    """Decimal context holding only the `prec` and `rounding` fields."""

    prec: int
    rounding: str

    def __init__(self, prec: int = 28,
                 rounding: str = "ROUND_HALF_EVEN") -> None:
        self.prec = prec
        self.rounding = rounding

    def copy(self) -> Context:
        """Return a copy of this context (CPython Context.copy semantics)."""
        return Context(self.prec, self.rounding)

    def create_decimal(self, value: unknown) -> Decimal:
        """Build a Decimal from `value` and round it to this context's `prec`."""
        d: Decimal = Decimal(value)
        d._apply_context(self)
        return d


_context: Context = Context()


def getcontext() -> Context:
    """Return the current context (default prec=28, ROUND_HALF_EVEN)."""
    return _context


def setcontext(ctx: Context) -> None:
    """Replace the current context; later operations use its prec and rounding."""
    global _context
    _context = ctx


class _LocalContext:
    """Context manager behind `localcontext()`: swap on entry, restore on exit.

    Restoration is unconditional, so one exception cannot leave the module-level
    context replaced. Returning False lets the exception propagate.
    """

    _saved: Context
    _current: Context

    def __init__(self, current: Context) -> None:
        self._saved = Context()
        self._current = current

    def __enter__(self) -> Context:
        global _context
        self._saved = _context
        _context = self._current
        return _context

    def __exit__(self, exc_type: unknown, exc: unknown, tb: unknown) -> bool:
        global _context
        _context = self._saved
        return False


def localcontext(ctx: unknown = 0) -> _LocalContext:
    """Return a temporary context manager.

    `with localcontext() as c:` uses a copy of the current context, so edits to
    `c.prec` stay inside the block; `with localcontext(Context(5)):` uses the
    given context.
    """
    # The parameter is statically unknown, and unknown values support neither
    # user method calls nor attribute reads (codegen limit). A Context passed in
    # explicitly is therefore used as-is (CPython copies it, a small difference:
    # mutating its fields inside the with-block reaches the caller's object).
    # Only the no-argument form copies, and that copy is required, otherwise the
    # edits inside the block would leak to the enclosing scope.
    if isinstance(ctx, Context):
        return _LocalContext(ctx)
    return _LocalContext(_context.copy())


# -- big integer helpers --


def _pow10(k: int) -> big:
    """Return 10 ** k for non-negative k."""
    p: big = 1
    i: int = 0
    while i < k:
        p = p * 10
        i = i + 1
    return p


def _ndigits(c: big) -> int:
    """Return the decimal digit count of a non-negative big (0 counts as 1)."""
    if c == 0:
        return 1
    return len(str(c))


def _digits_list(c: big) -> list[int]:
    """Return the decimal digits of a non-negative big as a list; 0 -> [0]."""
    out: list[int] = []
    v: big = c
    if v == 0:
        out.append(0)
        return out
    while v > 0:
        out.append(cast_i64(v % 10))
        v = v // 10
    out.reverse()
    return out


def _round_mag(q: big, drop: int, mode: str, sticky: bool) -> big:
    """Drop the low `drop` digits of the non-negative integer q, rounding by mode.

    `sticky` reports a non-zero remainder beyond the dropped digits (the tail of
    a long division), which turns an exact half into more than half.
    """
    if (mode != ROUND_HALF_EVEN and mode != ROUND_HALF_UP
            and mode != ROUND_DOWN and mode != ROUND_UP):
        raise ValueError("invalid rounding mode: " + mode)
    if drop <= 0:
        return q
    p: big = _pow10(drop)
    half: big = p // 2
    lo: big = q % p
    hi: big = q // p
    inc: bool = False
    if mode == ROUND_HALF_UP:
        if lo >= half:
            inc = True
    elif mode == ROUND_HALF_EVEN:
        if lo > half:
            inc = True
        elif lo == half:
            if sticky:
                inc = True
            elif hi % 2 == 1:
                inc = True
    elif mode == ROUND_UP:
        if lo != 0 or sticky:
            inc = True
    # ROUND_DOWN (and any unknown mode) truncates toward zero
    if inc:
        hi = hi + 1
    return hi


def _round_parts(sign: int, coeff: big, exp: int, prec: int,
                 mode: str) -> tuple[int, big, int]:
    """Round (sign, coeff, exp) to `prec` significant digits."""
    n: int = _ndigits(coeff)
    if n <= prec:
        return sign, coeff, exp
    drop: int = n - prec
    q: big = _round_mag(coeff, drop, mode, False)
    exp = exp + drop
    if _ndigits(q) > prec:
        q = q // 10
        exp = exp + 1
    return sign, q, exp


def _addsub_parts(sa: int, ca: big, ea: int, sb: int, cb: big, eb: int,
                  subtract: bool, prec: int, mode: str) -> tuple[int, big, int]:
    """Exact addition/subtraction kernel followed by context rounding."""
    sb_eff: int = sb
    if subtract:
        sb_eff = 1 - sb
    e: int = ea
    if eb < e:
        e = eb
    xa: big = ca * _pow10(ea - e)
    xb: big = cb * _pow10(eb - e)
    na: big = xa
    if sa == 1:
        na = 0 - xa
    nb: big = xb
    if sb_eff == 1:
        nb = 0 - xb
    n: big = na + nb
    sign: int = 0
    if n < 0:
        sign = 1
        n = 0 - n
    elif n == 0:
        # Sign of a zero result: -0 only when both effective operands are negative.
        sign = sa & sb_eff
    return _round_parts(sign, n, e, prec, mode)


def _div_parts(sa: int, ca: big, ea: int, sb: int, cb: big, eb: int,
               prec: int, mode: str) -> tuple[int, big, int]:
    """Exact quotient kernel: long division with correct rounding to `prec` digits."""
    if cb == 0:
        raise ZeroDivisionError("decimal division by zero")
    sign: int = sa ^ sb
    ideal: int = ea - eb
    if ca == 0:
        zero: big = 0
        return sign, zero, ideal
    da: int = _ndigits(ca)
    db: int = _ndigits(cb)
    k: int = prec + 1 + db - da
    if k < 0:
        k = 0
    q: big = 0
    r: big = 1
    while True:
        num: big = ca * _pow10(k)
        q = num // cb
        r = num % cb
        if r == 0:
            break
        if _ndigits(q) >= prec + 1:
            break
        k = k + 1
    exp: int = ideal - k
    if r == 0:
        # Exact quotient: keep trailing zeros at the CPython ideal exponent, not above.
        while exp < ideal and q % 10 == 0:
            q = q // 10
            exp = exp + 1
        if _ndigits(q) <= prec:
            return sign, q, exp
    # Note: the exact branch may already have stripped trailing zeros, so the
    # digit count and the exponent must be recomputed on the stripped value, or
    # the rounding happens at the wrong position (a 29-digit integer divided by
    # 1 lost a whole decimal order of magnitude in testing).
    nq: int = _ndigits(q)
    drop: int = nq - prec
    if drop < 0:
        drop = 0
    q2: big = _round_mag(q, drop, mode, r != 0)
    exp2: int = exp + drop
    if _ndigits(q2) > prec:
        q2 = q2 // 10
        exp2 = exp2 + 1
    return sign, q2, exp2


def _from_parts(sign: int, coeff: big, exp: int) -> Decimal:
    """Internal constructor: write sign/coefficient/exponent directly."""
    d: Decimal = Decimal("0")
    d._sign = sign
    d._coeff = coeff
    d._exp = exp
    return d


def _exp_text(e: int) -> str:
    if e < 0:
        return "-" + str(0 - e)
    return "+" + str(e)


def _cmp_parts(sa: int, ca: big, ea: int, sb: int, cb: big,
               eb: int) -> int:
    """Compare numerically, ignoring the sign of zero; returns -1, 0 or 1."""
    za: bool = False
    if ca == 0:
        za = True
    zb: bool = False
    if cb == 0:
        zb = True
    if za and zb:
        return 0
    if za:
        if sb == 1:
            return 1
        return -1
    if zb:
        if sa == 1:
            return -1
        return 1
    if sa != sb:
        if sa == 1:
            return -1
        return 1
    xa: big = ca
    xb: big = cb
    if ea > eb:
        xa = xa * _pow10(ea - eb)
    elif eb > ea:
        xb = xb * _pow10(eb - ea)
    m: int = 0
    if xa < xb:
        m = -1
    elif xa > xb:
        m = 1
    if sa == 1:
        m = 0 - m
    return m


# -- internal helpers for __format__ --
# All helpers work on (sign, coefficient, exponent) triples without building a
# Decimal, and follow CPython 3.14 _pydecimal item by item (_decimal matches it).


def _is_digit(ch: str) -> bool:
    return ch >= "0" and ch <= "9"


def _is_align(ch: str) -> bool:
    return ch == "<" or ch == ">" or ch == "=" or ch == "^"


def _zeros(k: int) -> str:
    out: str = ""
    i: int = 0
    while i < k:
        out = out + "0"
        i = i + 1
    return out


def _fmt_rescale(sign: int, coeff: big, exp: int, target: int,
                 mode: str) -> tuple[int, big, int]:
    """Rescale the exponent to `target` (CPython Decimal._rescale, no prec check)."""
    s: int = sign
    c: big = coeff
    e: int = target
    if c == 0:
        return s, c, e
    if exp >= target:
        c = c * _pow10(exp - target)
        return s, c, e
    keep: int = _ndigits(c) + exp - target
    if keep < 0:
        # Value < 10**(target-1): half and truncate give zero, only ROUND_UP carries.
        z: big = 0
        if mode == ROUND_UP:
            z = 1
        c = z
        return s, c, e
    c = _round_mag(c, _ndigits(c) - keep, mode, False)
    return s, c, e


def _fmt_round(sign: int, coeff: big, exp: int, places: int,
               mode: str) -> tuple[int, big, int]:
    """Round to `places` significant digits (CPython Decimal._round semantics)."""
    s: int = sign
    c: big = coeff
    e: int = exp
    if c == 0:
        return s, c, e
    adj: int = e + _ndigits(c) - 1
    s, c, e = _fmt_rescale(s, c, e, adj + 1 - places, mode)
    if c != 0:
        nadj: int = e + _ndigits(c) - 1
        if nadj != adj:
            # A carry changed the adjusted exponent (99.97 -> 100.0): rescale again.
            s, c, e = _fmt_rescale(s, c, e, nadj + 1 - places, mode)
    return s, c, e


def _fmt_sign(neg: int, sign: str) -> str:
    if neg == 1:
        return "-"
    if sign in ("+", " "):
        return sign
    return ""


def _fmt_group(digits: str, sep: str, min_width: int) -> str:
    """Insert sep every 3 digits; a positive min_width left-pads with zeros."""
    out: str = ""
    d: str = digits
    mw: int = min_width
    while True:
        ln: int = len(d)
        w: int = mw
        if ln > w:
            w = ln
        if w < 1:
            w = 1
        if w > 3:
            w = 3
        part: str = _zeros(w - ln)
        if ln > w:
            part = part + d[ln - w:ln]
            d = d[0:ln - w]
        else:
            part = part + d
            d = ""
        if out == "":
            out = part
        else:
            out = part + sep + out
        mw = mw - w
        if d == "" and mw <= 0:
            break
        mw = mw - len(sep)
    return out


def _fmt_align(sign: str, body: str, fill: str, align: str,
               width: int) -> str:
    """Pad the result to `width` characters (_format_align semantics)."""
    pad: int = width - len(sign) - len(body)
    if pad <= 0:
        return sign + body
    padding: str = fill * pad
    if align == "<":
        return sign + body + padding
    if align == "=":
        return sign + padding + body
    if align == "^":
        half: int = pad // 2
        return padding[0:half] + sign + body + padding[half:pad]
    return padding + sign + body


def _fmt_body(neg: int, intpart: str, fracpart: str, exp: int, ftype: str,
              sign: str, alt: bool, zeropad: bool, width: int, sep: str,
              fsep: str, fill: str, align: str) -> str:
    """Assemble fraction, exponent and percent sign, then group and pad."""
    sgn: str = _fmt_sign(neg, sign)
    fp: str = fracpart
    if fp != "" and fsep != "":
        grouped: str = ""
        pos: int = 0
        while pos < len(fp):
            chunk: str = fp[pos:pos + 3]
            if grouped == "":
                grouped = chunk
            else:
                grouped = grouped + fsep + chunk
            pos = pos + 3
        fp = grouped
    if fp != "" or alt:
        fp = "." + fp
    if exp != 0 or ftype == "e" or ftype == "E":
        ech: str = "e"
        if ftype in ("E", "G"):
            ech = "E"
        if exp < 0:
            fp = fp + ech + "-" + str(0 - exp)
        else:
            fp = fp + ech + "+" + str(exp)
    if ftype == "%":
        fp = fp + "%"
    mw: int = 0
    if zeropad:
        mw = width - len(fp) - len(sgn)
    return _fmt_align(sgn, _fmt_group(intpart, sep, mw) + fp, fill, align,
                      width)


class Decimal:
    """Fixed-point decimal number; see the module docstring for limits."""

    _sign: int
    _coeff: big
    _exp: int

    def __init__(self, value: unknown = "0", context: unknown = 0) -> None:
        # Sources: int/big use the exact decimal of str(), float uses the shortest
        # repr of str(), str is taken literally, and a Decimal copies its triple;
        # all of them are recognised in the unknown domain. context exists for
        # compatibility only and is ignored.
        self._sign = 0
        self._coeff = 0
        self._exp = 0
        if isinstance(value, Decimal):
            self._copy_from(value)
        elif isinstance(value, bool):
            if value:
                self._parse("1")
            else:
                self._parse("0")
        elif value is None:
            raise TypeError(
                "conversion from NoneType to Decimal is not supported")
        else:
            self._parse(str(value))
        # CPython 3.14 does not round str/int/big/Decimal input to the context
        # precision either (not even Decimal(float, ctx)), so this only accepts
        # the argument; Context.create_decimal is the rounding entry point. The
        # parameter stays for signature compatibility (Decimal(v, ctx) is common).

    def _apply_context(self, ctx: Context) -> None:
        """Round to `ctx.prec` significant digits with `ctx.rounding`."""
        self._sign, self._coeff, self._exp = _round_parts(
            self._sign, self._coeff, self._exp, ctx.prec, ctx.rounding)


    def _copy_from(self, o: Decimal) -> None:
        """Copy-construct from the triple directly, keeping exponent and zeros."""
        self._sign = o._sign
        self._coeff = o._coeff
        self._exp = o._exp

    def _parse(self, s: str) -> None:
        n: int = len(s)
        if n == 0:
            raise ValueError("Decimal(): empty string")
        i: int = 0
        sign: int = 0
        c: str = s[0]
        if c == "-" or c == "+":
            if c == "-":
                sign = 1
            i = 1
        int_start: int = i
        while i < n and s[i] >= "0" and s[i] <= "9":
            i = i + 1
        int_end: int = i
        frac_start: int = i
        frac_end: int = i
        if i < n and s[i] == ".":
            i = i + 1
            frac_start = i
            while i < n and s[i] >= "0" and s[i] <= "9":
                i = i + 1
            frac_end = i
        if int_end == int_start and frac_end == frac_start:
            # NaN/Infinity are unsupported: say so instead of calling them invalid.
            if int_start < n:
                c0: str = s[int_start]
                if c0 == "n" or c0 == "N" or c0 == "i" or c0 == "I":
                    raise ValueError(
                        "Decimal(): NaN and Infinity are not supported")
            raise ValueError("Decimal(): invalid literal")
        exp_val: int = 0
        if i < n and (s[i] == "e" or s[i] == "E"):
            i = i + 1
            esign: int = 1
            if i < n and (s[i] == "+" or s[i] == "-"):
                if s[i] == "-":
                    esign = -1
                i = i + 1
            estart: int = i
            while i < n and s[i] >= "0" and s[i] <= "9":
                i = i + 1
            if i == estart:
                raise ValueError("Decimal(): invalid exponent")
            exp_val = int(s[estart:i]) * esign
        if i != n:
            raise ValueError("Decimal(): invalid literal")
        coeff: big = 0
        j: int = int_start
        while j < int_end:
            coeff = coeff * 10 + (ord(s[j]) - 48)
            j = j + 1
        j = frac_start
        while j < frac_end:
            coeff = coeff * 10 + (ord(s[j]) - 48)
            j = j + 1
        frac_len: int = frac_end - frac_start
        self._sign = sign
        self._coeff = coeff
        self._exp = exp_val - frac_len

    # -- arithmetic --

    def __add__(self, o: object) -> Decimal:
        od: Decimal = _coerce_decimal(o)
        sign, coeff, exp = _addsub_parts(self._sign, self._coeff, self._exp,
                                         od._sign, od._coeff, od._exp, False,
                                         _context.prec, _context.rounding)
        return _from_parts(sign, coeff, exp)

    def __radd__(self, o: object) -> Decimal:
        return _coerce_decimal(o).__add__(self)

    def __sub__(self, o: object) -> Decimal:
        od: Decimal = _coerce_decimal(o)
        sign, coeff, exp = _addsub_parts(self._sign, self._coeff, self._exp,
                                         od._sign, od._coeff, od._exp, True,
                                         _context.prec, _context.rounding)
        return _from_parts(sign, coeff, exp)

    def __rsub__(self, o: object) -> Decimal:
        return _coerce_decimal(o).__sub__(self)

    def __mul__(self, o: object) -> Decimal:
        od: Decimal = _coerce_decimal(o)
        sign: int = self._sign ^ od._sign
        coeff: big = self._coeff * od._coeff
        exp: int = self._exp + od._exp
        sign, coeff, exp = _round_parts(sign, coeff, exp, _context.prec,
                                        _context.rounding)
        return _from_parts(sign, coeff, exp)

    def __rmul__(self, o: object) -> Decimal:
        return _coerce_decimal(o).__mul__(self)

    def __truediv__(self, o: object) -> Decimal:
        od: Decimal = _coerce_decimal(o)
        sign, coeff, exp = _div_parts(self._sign, self._coeff, self._exp,
                                      od._sign, od._coeff, od._exp,
                                      _context.prec, _context.rounding)
        return _from_parts(sign, coeff, exp)

    def __rtruediv__(self, o: object) -> Decimal:
        return _coerce_decimal(o).__truediv__(self)

    # -- unary operations (unary plus rounds too, as in CPython) --

    def __neg__(self) -> Decimal:
        # CPython's unary minus equals 0 - x, so a zero result is always +0.
        if self._coeff == 0:
            return _from_parts(0, 0, self._exp)
        return _from_parts(1 - self._sign, self._coeff, self._exp)

    def __abs__(self) -> Decimal:
        if self._coeff == 0:
            return _from_parts(0, 0, self._exp)
        return _from_parts(0, self._coeff, self._exp)

    def __pos__(self) -> Decimal:
        cp: Decimal = _from_parts(self._sign, self._coeff, self._exp)
        cp._apply_context(_context)
        return cp

    def __int__(self) -> int:
        v: big = self._coeff
        if self._exp >= 0:
            v = v * _pow10(self._exp)
        else:
            v = v // _pow10(0 - self._exp)
        if self._sign == 1:
            return 0 - int(v)
        return int(v)

    def __float__(self) -> float:
        return float(str(self))

    def __pow__(self, o: object) -> Decimal:
        if not isinstance(o, int):
            raise TypeError("unsupported Decimal exponent")
        e: int = o
        if e == 0:
            if self._coeff == 0:
                raise ValueError("0 ** 0 is undefined")
            return _from_parts(0, 1, 0)
        if e < 0:
            return _from_parts(0, 1, 0).__truediv__(self.__pow__(-e))
        result: Decimal = _from_parts(0, 1, 0)
        base: Decimal = self
        k: int = 0
        while k < e:
            result = result.__mul__(base)
            k += 1
        return result

    def __bool__(self) -> bool:
        return self._coeff != 0

    # -- comparison / hashing --

    def __eq__(self, o: object) -> bool:
        if not (isinstance(o, Decimal) or isinstance(o, int)):
            return False
        od: Decimal = _coerce_decimal(o)
        return _cmp_parts(self._sign, self._coeff, self._exp,
                          od._sign, od._coeff, od._exp) == 0

    def __ne__(self, o: object) -> bool:
        if not (isinstance(o, Decimal) or isinstance(o, int)):
            return True
        od: Decimal = _coerce_decimal(o)
        return _cmp_parts(self._sign, self._coeff, self._exp,
                          od._sign, od._coeff, od._exp) != 0

    def __lt__(self, o: object) -> bool:
        od: Decimal = _coerce_decimal(o)
        return _cmp_parts(self._sign, self._coeff, self._exp,
                          od._sign, od._coeff, od._exp) < 0

    def __le__(self, o: object) -> bool:
        od: Decimal = _coerce_decimal(o)
        return _cmp_parts(self._sign, self._coeff, self._exp,
                          od._sign, od._coeff, od._exp) <= 0

    def __gt__(self, o: object) -> bool:
        od: Decimal = _coerce_decimal(o)
        return _cmp_parts(self._sign, self._coeff, self._exp,
                          od._sign, od._coeff, od._exp) > 0

    def __ge__(self, o: object) -> bool:
        od: Decimal = _coerce_decimal(o)
        return _cmp_parts(self._sign, self._coeff, self._exp,
                          od._sign, od._coeff, od._exp) >= 0

    def compare(self, o: object) -> int:
        od: Decimal = _coerce_decimal(o)
        return _cmp_parts(self._sign, self._coeff, self._exp,
                          od._sign, od._coeff, od._exp)

    def __hash__(self) -> int:
        c: big = self._coeff
        e: int = self._exp
        sg: int = self._sign
        while c != 0 and c % 10 == 0:
            c = c // 10
            e = e + 1
        if c == 0:
            sg = 0
            e = 0
        return cast_i64(c * 31 + e + sg * 1000003)

    # -- text form --

    def __str__(self) -> str:
        ds: str = str(self._coeff)
        exp: int = self._exp
        nd: int = len(ds)
        adj: int = exp + nd - 1
        out: str = ""
        if exp <= 0 and adj >= -6:
            if exp == 0:
                out = ds
            else:
                point: int = nd + exp
                if point > 0:
                    out = ds[0:point] + "." + ds[point:nd]
                else:
                    zeros: str = ""
                    k: int = 0 - point
                    while k > 0:
                        zeros = zeros + "0"
                        k = k - 1
                    out = "0." + zeros + ds
        else:
            if nd == 1:
                out = ds + "E" + _exp_text(adj)
            else:
                out = ds[0:1] + "." + ds[1:nd] + "E" + _exp_text(adj)
        if self._sign == 1:
            out = "-" + out
        return out

    def __repr__(self) -> str:
        return "Decimal('" + str(self) + "')"

    # -- PEP 3101 formatting --

    def __format__(self, spec: str) -> str:
        """Format per CPython 3.14 Decimal format specs (see the module docstring)."""
        fill: str = " "
        align: str = ">"
        sign: str = "-"
        ftype: str = ""
        sep: str = ""
        fsep: str = ""
        width: int = 0
        precision: int = -1
        zeropad: bool = False
        alt: bool = False
        no_neg_0: bool = False
        has_fill: bool = False
        has_align: bool = False
        n: int = len(spec)
        i: int = 0
        # [[fill]align]
        if n >= 2 and _is_align(spec[1]):
            fill = spec[0]
            align = spec[1]
            has_fill = True
            has_align = True
            i = 2
        elif n >= 1 and _is_align(spec[0]):
            align = spec[0]
            has_align = True
            i = 1
        # sign
        if i < n:
            ch: str = spec[i]
            if ch == "+" or ch == " " or ch == "-":
                sign = ch
                i = i + 1
        # 'z': suppress the sign of negative zero (3.11+)
        if i < n and spec[i] == "z":
            no_neg_0 = True
            i = i + 1
        # '#': always show the decimal point
        if i < n and spec[i] == "#":
            alt = True
            i = i + 1
        # '0': zero padding, rejected together with fill/align
        if i < n and spec[i] == "0":
            zeropad = True
            i = i + 1
        if zeropad and (has_fill or has_align):
            raise ValueError("invalid format string")
        # width
        ws: int = i
        while i < n and _is_digit(spec[i]):
            i = i + 1
        if i > ws:
            width = int(spec[ws:i])
        # thousands separator
        if i < n and (spec[i] == "," or spec[i] == "_"):
            sep = spec[i]
            i = i + 1
        # precision ('.' must be followed by a digit or separator, else invalid)
        if i + 1 < n and spec[i] == ".":
            if _is_digit(spec[i + 1]) or spec[i + 1] == "," or spec[i + 1] == "_":
                i = i + 1
                ps: int = i
                while i < n and _is_digit(spec[i]):
                    i = i + 1
                if i > ps:
                    precision = int(spec[ps:i])
                if i < n and (spec[i] == "," or spec[i] == "_"):
                    fsep = spec[i]
                    i = i + 1
        # type
        if i < n:
            ch = spec[i]
            if (ch == "e" or ch == "E" or ch == "f" or ch == "F" or ch == "g"
                    or ch == "G" or ch == "n" or ch == "%"):
                ftype = ch
                i = i + 1
        if i != n:
            raise ValueError("invalid format string")
        # precision 0 is meaningless for g/G and the empty spec; CPython uses 1.
        if precision == 0 and (ftype == "" or ftype == "g" or ftype == "G"
                               or ftype == "n"):
            precision = 1
        if ftype == "":
            # DefaultContext.capitals is 1 in CPython 3.14, so the empty spec is 'G'.
            ftype = "G"
        if ftype == "n":
            raise ValueError("decimal format type 'n' needs locale; "
                             "not supported")
        mode: str = _context.rounding
        s: int = self._sign
        c: big = self._coeff
        e: int = self._exp
        if ftype == "%":
            e = e + 2
        # Round by precision: e/E by significant digits, f/F/% fixed, g/G only if wide.
        if precision >= 0:
            if ftype == "e" or ftype == "E":
                s, c, e = _fmt_round(s, c, e, precision + 1, mode)
            elif ftype == "f" or ftype == "F" or ftype == "%":
                s, c, e = _fmt_rescale(s, c, e, 0 - precision, mode)
            else:
                if _ndigits(c) > precision:
                    s, c, e = _fmt_round(s, c, e, precision, mode)
        # A zero with a positive exponent cannot be written in fixed form: use 0E+0.
        if c == 0 and e > 0 and (ftype == "f" or ftype == "F"
                                 or ftype == "%"):
            s, c, e = _fmt_rescale(s, c, e, 0, mode)
        asg: int = s
        if c == 0 and no_neg_0 and s == 1:
            asg = 0
        # decimal point position
        nd: int = _ndigits(c)
        left: int = e + nd
        dot: int = 1
        if ftype == "e" or ftype == "E":
            if c == 0 and precision >= 0:
                dot = 1 - precision
        elif ftype == "f" or ftype == "F" or ftype == "%":
            dot = left
        else:
            if e <= 0 and left > -6:
                dot = left
        ds: str = str(c)
        intpart: str = ""
        fracpart: str = ""
        if dot < 0:
            intpart = "0"
            fracpart = _zeros(0 - dot) + ds
        elif dot > nd:
            intpart = ds + _zeros(dot - nd)
        else:
            intpart = ds[0:dot]
            if intpart == "":
                intpart = "0"
            fracpart = ds[dot:nd]
        return _fmt_body(asg, intpart, fracpart, left - dot, ftype, sign,
                         alt, zeropad, width, sep, fsep, fill, align)

    # -- CPython-compatible query methods --

    def is_zero(self) -> bool:
        return self._coeff == 0

    def is_signed(self) -> bool:
        return self._sign == 1

    def copy_abs(self) -> Decimal:
        if self._coeff == 0:
            return _from_parts(0, 0, self._exp)
        return _from_parts(0, self._coeff, self._exp)

    def copy_negate(self) -> Decimal:
        return _from_parts(1 - self._sign, self._coeff, self._exp)

    def adjusted(self) -> int:
        if self._coeff == 0:
            return self._exp
        return self._exp + _ndigits(self._coeff) - 1

    def as_tuple(self) -> tuple[int, tuple[int, ...], int]:
        lst: list[int] = _digits_list(self._coeff)
        ds: tuple[int, ...] = tuple(lst)
        return (self._sign, ds, self._exp)

    def to_integral_value(self, rounding: str = "") -> Decimal:
        """Round to an integral value (CPython Decimal.to_integral_value semantics)."""
        if self._exp >= 0:
            return _from_parts(self._sign, self._coeff, self._exp)
        return self.quantize(_from_parts(0, 1, 0), rounding)

    def quantize(self, exp: Decimal, rounding: str = "") -> Decimal:
        mode: str = rounding
        if mode == "":
            mode = _context.rounding
        target: int = exp._exp
        sign: int = self._sign
        coeff: big = self._coeff
        cur: int = self._exp
        if cur >= target:
            coeff = coeff * _pow10(cur - target)
        else:
            coeff = _round_mag(coeff, target - cur, mode, False)
        if coeff == 0:
            sign = self._sign
        if _ndigits(coeff) > _context.prec:
            raise ValueError("quantize result has too many digits")
        return _from_parts(sign, coeff, target)

    def to_integral(self, rounding: str = "",
                    context: object = None) -> Decimal:
        if self._exp >= 0:
            return _from_parts(self._sign, self._coeff, self._exp)
        return self.quantize(_from_parts(0, 1, 0), rounding)

    def to_integral_exact(self, rounding: str = "",
                          context: object = None) -> Decimal:
        return self.to_integral(rounding, context)

    def normalize(self, context: object = None) -> Decimal:
        c: big = self._coeff
        e: int = self._exp
        if c == 0:
            return _from_parts(self._sign, 0, 0)
        while c % 10 == 0:
            c = c // 10
            e = e + 1
        s2, c2, e2 = _round_parts(self._sign, c, e, _context.prec,
                                  _context.rounding)
        return _from_parts(s2, c2, e2)

    def as_integer_ratio(self) -> tuple[big, big]:
        n: big = self._coeff
        d: big = 1
        if self._exp >= 0:
            n = n * _pow10(self._exp)
        else:
            d = _pow10(0 - self._exp)
        g: big = _gcd_dec(n, d)
        if g > 1:
            n = n // g
            d = d // g
        if self._sign == 1:
            n = -n
        return (n, d)

    def is_finite(self) -> bool:
        return True

    def is_infinite(self) -> bool:
        return False

    def is_nan(self) -> bool:
        return False

    def is_qnan(self) -> bool:
        return False

    def is_snan(self) -> bool:
        return False

    def is_canonical(self) -> bool:
        return True

    def is_subnormal(self, context: object = None) -> bool:
        return False

    def max(self, other: Decimal) -> Decimal:
        if self.compare(other) >= 0:
            return self
        return other

    def min(self, other: Decimal) -> Decimal:
        if self.compare(other) <= 0:
            return self
        return other

    def copy_sign(self, other: Decimal) -> Decimal:
        return _from_parts(other._sign, self._coeff, self._exp)

    def to_eng_string(self) -> str:
        return _eng_string(self)


def _coerce_decimal(o: object) -> Decimal:
    if isinstance(o, Decimal):
        return o
    if isinstance(o, int):
        return Decimal(str(o))
    raise TypeError("unsupported operand type for Decimal")


def _gcd_dec(a: big, b: big) -> big:
    x: big = a
    y: big = b
    if x < 0:
        x = -x
    while y != 0:
        t: big = x % y
        x = y
        y = t
    return x


def _fixed_str(d: Decimal) -> str:
    sign_s: str = ""
    if d._sign == 1:
        sign_s = "-"
    ds: str = str(d._coeff)
    nd: int = len(ds)
    exp: int = d._exp
    if exp >= 0:
        return sign_s + ds + _zeros(exp)
    point: int = nd + exp
    if point > 0:
        return sign_s + ds[0:point] + "." + ds[point:nd]
    return sign_s + "0." + _zeros(0 - point) + ds


def _eng_string(d: Decimal) -> str:
    if d._coeff == 0:
        return str(d)
    ds: str = str(d._coeff)
    nd: int = len(ds)
    order: int = d._exp + nd - 1
    if d._exp <= 0 and order >= -6:
        return _fixed_str(d)
    e3: int = (order // 3) * 3
    if e3 == 0:
        return _fixed_str(d)
    sign_s: str = ""
    if d._sign == 1:
        sign_s = "-"
    # Mantissa point position: for a multiple-of-3 exponent the integer part
    # keeps 1..3 digits.
    int_digits: int = order - e3 + 1
    if int_digits <= nd:
        mant: str = ds[0:int_digits] + "." + ds[int_digits:nd]
    else:
        mant = ds + _zeros(int_digits - nd)
    if e3 > 0:
        return sign_s + mant + "E+" + str(e3)
    return sign_s + mant + "E" + str(e3)
