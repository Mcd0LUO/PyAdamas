"""hmac 模块的 pyadamas 子集（纯 pyadamas 源码，随编译器分发）。

覆盖 HMAC-MD5 / SHA-1 / SHA-224 / SHA-256 / SHA-384 / SHA-512 / SHA-3 等：
`new(key, msg=None, digestmod="")` 返回带 update / digest / hexdigest /
copy / name / digest_size / block_size 的对象。digestmod 可以是字符串名
（如 "sha256"、"sha-256"）或 hashlib 风格的散列构造函数（如
hashlib.sha256）；与 CPython 一致，省略 digestmod 抛
TypeError("Missing required argument 'digestmod'.")。
另提供 compare_digest（str/bytes 恒定时间比较，混比/非 ASCII 抛
TypeError）。
"""

import hashlib
from typing import cast


def _norm_name(name: str) -> str:
    return name.lower().replace("-", "").replace("_", "")


def _known_callable(mod: object) -> str:
    # 注意：PA 的 isinstance(函数, str) 为真（函数值运行期标签限制），不能
    # 靠 isinstance 区分字符串与散列构造函数；这里先按值比较已知的
    # hashlib 构造函数（函数值 == 比较是安全的）。
    if mod is hashlib.md5:
        return "md5"
    if mod is hashlib.sha1:
        return "sha1"
    if mod is hashlib.sha224:
        return "sha224"
    if mod is hashlib.sha256:
        return "sha256"
    if mod is hashlib.sha384:
        return "sha384"
    if mod is hashlib.sha512:
        return "sha512"
    if mod is hashlib.sha3_224:
        return "sha3_224"
    if mod is hashlib.sha3_256:
        return "sha3_256"
    if mod is hashlib.sha3_384:
        return "sha3_384"
    if mod is hashlib.sha3_512:
        return "sha3_512"
    if mod is hashlib.shake_128:
        return "shake_128"
    if mod is hashlib.shake_256:
        return "shake_256"
    return ""


def _digest_data(name: str, data: bytes) -> bytes:
    h = hashlib.new(name)
    h.update(data)
    return h.digest()


class HMAC:
    name: str
    block_size: int
    digest_size: int
    key_bytes: bytes
    data: bytes
    _name: str

    def __init__(self, key: bytes, msg: object = None, digestmod: object = "") -> None:
        kn = _known_callable(digestmod)
        if len(kn) > 0:
            self._name = kn
        else:
            if digestmod is None:
                raise TypeError("Missing required argument 'digestmod'.")
            n = _norm_name(cast(str, digestmod))
            if len(n) == 0:
                raise TypeError("Missing required argument 'digestmod'.")
            self._name = n
        obj = hashlib.new(self._name)
        self.block_size = obj.block_size
        self.digest_size = obj.digest_size
        self.name = "hmac-" + self._name
        self.key_bytes = key
        if msg is None:
            self.data = b""
        else:
            self.data = cast(bytes, msg)

    def update(self, msg: bytes) -> None:
        self.data = self.data + msg

    def _normalized_key(self) -> bytes:
        k = self.key_bytes
        if len(k) > self.block_size:
            k = _digest_data(self._name, k)
        if len(k) < self.block_size:
            k = k + bytes(self.block_size - len(k))
        return k

    def digest(self) -> bytes:
        k = self._normalized_key()
        ipad: list[int] = []
        opad: list[int] = []
        for b in k:
            ipad.append(b ^ 54)
            opad.append(b ^ 92)
        inner = _digest_data(self._name, bytes(ipad) + self.data)
        return _digest_data(self._name, bytes(opad) + inner)

    def hexdigest(self) -> str:
        d = self.digest()
        chars = "0123456789abcdef"
        parts: list[str] = []
        for b in d:
            parts.append(chars[b >> 4])
            parts.append(chars[b & 15])
        return "".join(parts)

    def copy(self) -> "HMAC":
        c = HMAC(self.key_bytes, self.data, self._name)
        c.name = self.name
        c.block_size = self.block_size
        c.digest_size = self.digest_size
        return c


def new(key: bytes, msg: object = None, digestmod: object = "") -> HMAC:
    return HMAC(key, msg, digestmod)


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
    if isinstance(a, str) and isinstance(b, str):
        return _cmp_bytes(_ascii_bytes(cast(str, a)), _ascii_bytes(cast(str, b)))
    if isinstance(a, bytes) and isinstance(b, bytes):
        return _cmp_bytes(cast(bytes, a), cast(bytes, b))
    raise TypeError("unsupported operand types(s) or combination of types")
