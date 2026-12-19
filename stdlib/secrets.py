"""secrets —— 生成安全的随机数/令牌（纯 pyadamas 源码，stdlib3）。

覆盖 token_bytes / token_hex / token_urlsafe / randbelow / randbits /
choice / compare_digest（以及别名 token_urlsafe 用到的 base64 路径）。

语义边界（轻量标尺）：
- **随机源是 os.urandom**（/dev/urandom 的 C 胶水原语）：与 CPython
  SystemRandom 同源，可用于真实的安全令牌；os.urandom 不可用时运行期会
  抛异常（不再静默退回内建 random）。
- nbytes 默认 32（用 None 哨兵，与 CPython 一致）；显式负数抛
  ValueError("negative argument not allowed")。
- randbits(k) 走 int64：k <= 64 结果为正；k > 64 按 int64 回绕（文档化）。
- compare_digest 按 CPython 口径区分 str/bytes：混比抛 TypeError；
  str 含非 ASCII 字符抛 TypeError（同 CPython 的 ASCII 限制）。
"""

import base64
import os
from typing import cast

_HEX = "0123456789abcdef"

_DEFAULT_BYTES = 32
_UNSET = -999999999


def token_bytes(nbytes: int = -999999999) -> bytes:
    """返回 nbytes 个随机字节（默认 32）。"""
    n: int = _DEFAULT_BYTES
    if nbytes != _UNSET:
        n = nbytes
    if n < 0:
        raise ValueError("negative argument not allowed")
    return os.urandom(n)


def token_hex(nbytes: int = -999999999) -> str:
    """返回 2*nbytes 个十六进制字符（默认 64）。"""
    data = token_bytes(nbytes)
    out: list[str] = []
    for b in data:
        out.append(_HEX[b >> 4])
        out.append(_HEX[b & 15])
    return "".join(out)


def token_urlsafe(nbytes: int = -999999999) -> str:
    """返回 URL 安全的 base64 文本（去掉 = 填充）。"""
    data = token_bytes(nbytes)
    text = base64.urlsafe_b64encode(data).decode("ascii")
    n = len(text)
    while n > 0:
        if text[n - 1] == "=":
            n -= 1
        else:
            break
    return text[:n]


def randbits(k: int) -> int:
    """返回 k 个随机比特组成的 int（k <= 64 时非负）。"""
    if k < 0:
        raise ValueError("number of bits must be non-negative")
    if k == 0:
        return 0
    nbytes = (k + 7) // 8
    raw = os.urandom(nbytes)
    value = 0
    i = 0
    rem = k % 8
    while i < nbytes:
        b = raw[i]
        if i == 0 and rem != 0:
            b = b & ((1 << rem) - 1)
        value = value * 256 + b
        i += 1
    return value


def randbelow(n: int) -> int:
    """返回 [0, n) 的随机 int（拒绝采样，无模偏差）。"""
    if n <= 0:
        raise ValueError("Upper bound must be positive.")
    k = n.bit_length()
    r = randbits(k)
    while r >= n:
        r = randbits(k)
    return r


def _choice_seq(seq: list[unknown]) -> unknown:
    s: list[unknown] = seq
    n = len(s)
    if n == 0:
        raise IndexError("Cannot choose from an empty sequence")
    return s[randbelow(n)]


def _choice_str(seq: str) -> str:
    n = len(seq)
    if n == 0:
        raise IndexError("Cannot choose from an empty sequence")
    return seq[randbelow(n)]


def choice(seq: unknown) -> unknown:
    """从非空序列（list/tuple/str/bytes）里等概率取一个元素。"""
    if isinstance(seq, str):
        return _choice_str(cast(str, seq))
    return _choice_seq(seq)


def _ascii_bytes(s: str) -> bytes:
    out: list[int] = []
    for ch in s:
        c = ord(ch)
        if c > 127:
            raise TypeError("comparing strings with non-ASCII characters is not supported")
        out.append(c)
    return bytes(out)


def _cmp_bytes(left: bytes, right: bytes) -> bool:
    if len(left) != len(right):
        return False
    diff = 0
    i = 0
    while i < len(left):
        diff = diff | (left[i] ^ right[i])
        i += 1
    return diff == 0


def compare_digest(a: object, b: object) -> bool:
    """恒定时间比较两个 str/bytes（长度不同直接 False）。

    与 CPython 一致：str 与 bytes 混比抛 TypeError；str 含非 ASCII 抛
    TypeError。
    """
    if isinstance(a, str) and isinstance(b, str):
        return _cmp_bytes(_ascii_bytes(cast(str, a)), _ascii_bytes(cast(str, b)))
    if isinstance(a, bytes) and isinstance(b, bytes):
        return _cmp_bytes(cast(bytes, a), cast(bytes, b))
    raise TypeError("unsupported operand types(s) or combination of types")
