"""fractions 模块的 pyadamas 子集（纯 pyadamas 源码，随编译器分发）。

Fraction 用两个 **big**（任意精度整数）字段保存规范化后的分子/分母，
分母恒正、零分子分母为 1。数值语义与 CPython fractions.Fraction 的
精确有理数一致；规范化由本模块自带的 Euclid 最大公约数完成。

覆盖：int/big/float/str/Fraction 构造；与 int/Fraction 的 + - * / ** 及
比较（float 参与构造/比较也按 CPython 的精确有理数口径）；一元 +/-/abs/
float/int/bool；is_integer / as_integer_ratio / limit_denominator；
round()（银行家舍入，ndigits 为正/负）、math.floor/ceil/trunc；str/repr。

语义边界（与 CPython 的差异，均为有意）：
- 构造接受 int/big/float/str/Fraction；不支持 Decimal 构造。
- float 构造按 IEEE-754 位精确展开（经 struct.pack 取位），与 CPython 一致；
  NaN 抛 ValueError、Infinity 抛 OverflowError。
- 与 float 的 + - * / 返回精确 Fraction（CPython 返回 float）；比较与 ==
  按精确值比较（与 CPython 一致）。
- 暂不接受 Fraction 以外的自定义 Rational 类；** 只支持整数指数
  （非整数指数 CPython 返回 float）。
- math.floor()/ceil()/trunc() 走 __floor__/__ceil__/__trunc__；
  哈希值是本模块自己的折叠（cast_i64(n * 31 + d)），与 CPython 的数值
  不同，但满足「相等对象哈希相等」的契约。
- 公开字符串形式不变：str 为 `n` 或 `n/d`，repr 为
  `Fraction(n, d)`，属性名仍为 numerator/denominator。
"""

import math
import struct


def _gcd_big(a: big, b: big) -> big:
    """big 上的 Euclid 最大公约数（结果非负；gcd(0,0)=0）。"""
    x: big = a
    y: big = b
    if x < 0:
        x = -x
    if y < 0:
        y = -y
    while y != 0:
        t: big = x % y
        x = y
        y = t
    return x


def _pow10_big(k: int) -> big:
    p: big = 1
    i: int = 0
    while i < k:
        p = p * 10
        i += 1
    return p


def _digit(c: str) -> bool:
    return c >= "0" and c <= "9"


def _clean_underscores(t: str) -> str:
    out: str = ""
    i: int = 0
    n: int = len(t)
    while i < n:
        c: str = t[i]
        if c == "_":
            ok_prev: bool = i > 0 and _digit(t[i - 1])
            ok_next: bool = i + 1 < n and _digit(t[i + 1])
            if not (ok_prev and ok_next):
                raise ValueError("invalid underscore in Fraction literal")
            i += 1
            continue
        out = out + c
        i += 1
    return out


def _parse_int_big(raw: str) -> big:
    t: str = _clean_underscores(raw.strip())
    n: int = len(t)
    if n == 0:
        raise ValueError("empty integer")
    i: int = 0
    sign: int = 1
    if t[0] == "+":
        i = 1
    elif t[0] == "-":
        sign = -1
        i = 1
    if i >= n:
        raise ValueError("bad integer")
    v: big = 0
    while i < n:
        c: str = t[i]
        if not _digit(c):
            raise ValueError("bad integer")
        v = v * 10 + (ord(c) - 48)
        i += 1
    if sign < 0:
        return -v
    return v


def _parse_decimal_big(raw: str) -> tuple[big, big]:
    """解析十进制/科学计数法字符串（可有 '.'、e/E、下划线与前导符号）。"""
    t: str = _clean_underscores(raw.strip())
    n: int = len(t)
    if n == 0:
        raise ValueError("empty decimal")
    i: int = 0
    neg: bool = False
    if t[i] == "+":
        i += 1
    elif t[i] == "-":
        neg = True
        i += 1
    coeff: big = 0
    frac_len: int = 0
    digits: int = 0
    in_frac: bool = False
    while i < n:
        c: str = t[i]
        if _digit(c):
            coeff = coeff * 10 + (ord(c) - 48)
            digits += 1
            if in_frac:
                frac_len += 1
            i += 1
            continue
        if c == "." and not in_frac:
            in_frac = True
            i += 1
            continue
        break
    if digits == 0:
        raise ValueError("no digits")
    exp_val: int = 0
    if i < n and (t[i] == "e" or t[i] == "E"):
        i += 1
        esign: int = 1
        if i < n and (t[i] == "+" or t[i] == "-"):
            if t[i] == "-":
                esign = -1
            i += 1
        estart: int = i
        ev: int = 0
        while i < n and _digit(t[i]):
            ev = ev * 10 + (ord(t[i]) - 48)
            i += 1
        if i == estart:
            raise ValueError("bad exponent")
        exp_val = ev * esign
    if i != n:
        raise ValueError("trailing characters")
    if neg:
        coeff = -coeff
    e: int = exp_val - frac_len
    if e >= 0:
        return (coeff * _pow10_big(e), 1)
    return (coeff, _pow10_big(-e))


def _parse_fraction_str(s: str) -> tuple[big, big]:
    t: str = s.strip()
    slash: int = t.find("/")
    if slash >= 0:
        if t.find("/", slash + 1) >= 0:
            raise ValueError("more than one slash")
        a: str = t[:slash].strip()
        b: str = t[slash + 1:].strip()
        return (_parse_int_big(a), _parse_int_big(b))
    return _parse_decimal_big(t)


def _float_ratio(x: float) -> tuple[big, big]:
    """float 的精确二进制有理数展开（等价于 CPython float.as_integer_ratio）。"""
    if math.isnan(x):
        raise ValueError("cannot convert NaN to integer ratio")
    if math.isinf(x):
        raise OverflowError("cannot convert Infinity to integer ratio")
    if x == 0.0:
        return (0, 1)
    bs: bytes = struct.pack(">d", x)
    b0: int = bs[0]
    b1: int = bs[1]
    sign: int = b0 >> 7
    exp: int = ((b0 & 127) << 4) | (b1 >> 4)
    frac: big = b1 & 15
    j: int = 2
    while j < 8:
        frac = (frac << 8) | bs[j]
        j += 1
    mant: big = frac
    e2: int = -1074
    if exp != 0:
        mant = (1 << 52) | frac
        e2 = exp - 1023 - 52
    num: big = mant
    den: big = 1
    if e2 >= 0:
        num = mant << e2
    else:
        den = 1 << (-e2)
    if sign == 1:
        num = -num
    return (num, den)


class Fraction:
    numerator: big
    denominator: big

    def __init__(self, numerator: object = 0,
                 denominator: object = "__fraction_denominator_unset__") -> None:
        n: big = 0
        d: big = 1
        # 省略用串哨兵（兼容旧调用点的默认参数表示）；0.953 起动态域
        # None 单例盒与整数 0 已可区分，显式 None 与 0 仍按 CPython 口径分流
        # （isinstance(None, int) 为 False，0 为 True）。
        single: bool = False
        if denominator == "__fraction_denominator_unset__":
            single = True
        elif denominator is None and not isinstance(denominator, int):
            single = True
        if single:
            if isinstance(numerator, Fraction):
                self.numerator = numerator.numerator
                self.denominator = numerator.denominator
                return
            if isinstance(numerator, str):
                try:
                    n, d = _parse_fraction_str(numerator)
                except ValueError:
                    raise ValueError("Invalid literal for Fraction: " + repr(numerator))
            elif isinstance(numerator, float):
                n, d = _float_ratio(numerator)
            elif isinstance(numerator, int):
                n = numerator
                d = 1
            else:
                raise TypeError(
                    "argument should be a string or a Rational instance")
        else:
            if isinstance(numerator, str) or isinstance(numerator, float) \
                    or isinstance(denominator, str) or isinstance(denominator, float):
                raise TypeError("both arguments should be Rational instances")
            n1: big = 0
            d1: big = 1
            n2: big = 0
            d2: big = 1
            if isinstance(numerator, Fraction):
                n1 = numerator.numerator
                d1 = numerator.denominator
            elif isinstance(numerator, int):
                n1 = numerator
                d1 = 1
            else:
                raise TypeError(
                    "both arguments should be Rational instances")
            if isinstance(denominator, Fraction):
                n2 = denominator.numerator
                d2 = denominator.denominator
            elif isinstance(denominator, int):
                n2 = denominator
                d2 = 1
            else:
                raise TypeError(
                    "both arguments should be Rational instances")
            if n2 == 0:
                raise ZeroDivisionError("Fraction(" + str(n1) + ", 0)")
            n = n1 * d2
            d = d1 * n2
        if d == 0:
            raise ZeroDivisionError("Fraction(" + str(n) + ", 0)")
        if d < 0:
            n = -n
            d = -d
        g: big = _gcd_big(n, d)
        if g > 1:
            n = n // g
            d = d // g
        self.numerator = n
        self.denominator = d

    def _ratio_of(self, o: object) -> tuple[big, big]:
        if isinstance(o, Fraction):
            return (o.numerator, o.denominator)
        if isinstance(o, int):
            return (o, 1)
        if isinstance(o, float):
            return _float_ratio(o)
        raise TypeError("unsupported Fraction operand")

    def __neg__(self) -> Fraction:
        """一元负号：分子取反（分母恒正）。0.952 起可用。"""
        return Fraction(-self.numerator, self.denominator)

    def __pos__(self) -> Fraction:
        return Fraction(self.numerator, self.denominator)

    def __abs__(self) -> Fraction:
        """绝对值：分子取绝对值。"""
        return Fraction(abs(self.numerator), self.denominator)

    def __float__(self) -> float:
        """转 float（分子/分母各自转 float 后相除）。"""
        return float(self.numerator) / float(self.denominator)

    def __int__(self) -> int:
        n: big = self.numerator
        if n < 0:
            return -((-n) // self.denominator)
        return n // self.denominator

    def __bool__(self) -> bool:
        return self.numerator != 0

    def __add__(self, o: object) -> Fraction:
        n2, d2 = self._ratio_of(o)
        return Fraction(self.numerator * d2 + n2 * self.denominator,
                        self.denominator * d2)

    def __radd__(self, o: object) -> Fraction:
        return self.__add__(o)

    def __sub__(self, o: object) -> Fraction:
        n2, d2 = self._ratio_of(o)
        return Fraction(self.numerator * d2 - n2 * self.denominator,
                        self.denominator * d2)

    def __rsub__(self, o: object) -> Fraction:
        n2, d2 = self._ratio_of(o)
        return Fraction(n2 * self.denominator - self.numerator * d2,
                        self.denominator * d2)

    def __mul__(self, o: object) -> Fraction:
        n2, d2 = self._ratio_of(o)
        return Fraction(self.numerator * n2,
                        self.denominator * d2)

    def __rmul__(self, o: object) -> Fraction:
        return self.__mul__(o)

    def __truediv__(self, o: object) -> Fraction:
        n2, d2 = self._ratio_of(o)
        if n2 == 0:
            raise ZeroDivisionError("Fraction division by zero")
        return Fraction(self.numerator * d2,
                        self.denominator * n2)

    def __rtruediv__(self, o: object) -> Fraction:
        n2, d2 = self._ratio_of(o)
        if self.numerator == 0:
            raise ZeroDivisionError("Fraction division by zero")
        return Fraction(n2 * self.denominator, d2 * self.numerator)

    def __pow__(self, o: object) -> Fraction:
        if not isinstance(o, int):
            raise TypeError("Fraction exponent must be an integer")
        e: int = o
        if e == 0:
            return Fraction(1, 1)
        base_n: big = self.numerator
        base_d: big = self.denominator
        if e < 0:
            if base_n == 0:
                raise ZeroDivisionError("0 cannot be raised to a negative power")
            t: big = base_n
            base_n = base_d
            base_d = t
            e = -e
        rn: big = 1
        rd: big = 1
        k: int = 0
        while k < e:
            rn = rn * base_n
            rd = rd * base_d
            k += 1
        return Fraction(rn, rd)

    def _cmp(self, o: object) -> int:
        n2, d2 = self._ratio_of(o)
        left: big = self.numerator * d2
        right: big = n2 * self.denominator
        if left < right:
            return -1
        if left > right:
            return 1
        return 0

    def __eq__(self, o: object) -> bool:
        if isinstance(o, Fraction) or isinstance(o, int) or isinstance(o, float):
            return self._cmp(o) == 0
        return False

    def __ne__(self, o: object) -> bool:
        if isinstance(o, Fraction) or isinstance(o, int) or isinstance(o, float):
            return self._cmp(o) != 0
        return True

    def __lt__(self, o: object) -> bool:
        return self._cmp(o) < 0

    def __le__(self, o: object) -> bool:
        return self._cmp(o) <= 0

    def __gt__(self, o: object) -> bool:
        return self._cmp(o) > 0

    def __ge__(self, o: object) -> bool:
        return self._cmp(o) >= 0

    def __hash__(self) -> int:
        return cast_i64(self.numerator * 31 + self.denominator)

    def __str__(self) -> str:
        if self.denominator == 1:
            return str(self.numerator)
        return str(self.numerator) + "/" + str(self.denominator)

    def __repr__(self) -> str:
        return ("Fraction(" + str(self.numerator) + ", "
                + str(self.denominator) + ")")

    def is_integer(self) -> bool:
        return self.denominator == 1

    def as_integer_ratio(self) -> tuple[big, big]:
        return (self.numerator, self.denominator)

    def limit_denominator(self, max_denominator: int = 1000000) -> Fraction:
        if max_denominator < 1:
            raise ValueError("max_denominator should be at least 1")
        if self.denominator <= max_denominator:
            return Fraction(self)
        p0: big = 0
        q0: big = 1
        p1: big = 1
        q1: big = 0
        n: big = self.numerator
        d: big = self.denominator
        while True:
            a: big = n // d
            q2: big = q0 + a * q1
            if q2 > max_denominator:
                break
            op1: big = p1
            oq1: big = q1
            p1 = p0 + a * op1
            q1 = q0 + a * oq1
            p0 = op1
            q0 = oq1
            t: big = n - a * d
            n = d
            d = t
        k: big = (max_denominator - q0) // q1
        bound1: Fraction = Fraction(p0 + k * p1, q0 + k * q1)
        bound2: Fraction = Fraction(p1, q1)
        d1: Fraction = bound1 - self
        d2: Fraction = bound2 - self
        if abs(d2) <= abs(d1):
            return bound2
        return bound1

    def __round__(self, ndigits: object = None) -> object:
        if ndigits is None:
            return self._round_int(self.numerator, self.denominator)
        k: int = ndigits
        if k >= 0:
            scale: big = _pow10_big(k)
            q: big = self._round_int(self.numerator * scale, self.denominator)
            return Fraction(q, scale)
        scale2: big = _pow10_big(-k)
        q2: big = self._round_int(self.numerator, self.denominator * scale2)
        return Fraction(q2 * scale2, 1)

    def _round_int(self, n: big, d: big) -> big:
        # 银行家舍入：d > 0；Python 的 // 向下取整，余数 0 <= r < d。
        q: big = n // d
        r: big = n - q * d
        twice: big = r * 2
        if twice > d:
            return q + 1
        if twice == d and q % 2 != 0:
            return q + 1
        return q

    def __floor__(self) -> int:
        return self.numerator // self.denominator

    def __ceil__(self) -> int:
        return -((-self.numerator) // self.denominator)

    def __trunc__(self) -> int:
        if self.numerator < 0:
            return -((-self.numerator) // self.denominator)
        return self.numerator // self.denominator
