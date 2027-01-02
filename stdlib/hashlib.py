"""Hash digests: md5, sha1, sha224/256/384/512, sha3_224/256/384/512 and shake_128/256.

Also provides new / file_digest / pbkdf2_hmac and algorithms_guaranteed /
algorithms_available. Every digest object offers update / digest / hexdigest /
copy plus the name / digest_size / block_size attributes; digests are computed
over bytes and match CPython byte for byte.

Semantic boundaries:
- blake2b / blake2s / scrypt are not implemented (rarely needed, or they need
  extra memory primitives); new() raises ValueError("unsupported hash type ...")
  for an unknown algorithm.
- usedforsecurity is accepted but has no effect (pa has no FIPS mode).
- SHA-224/384/512 and SHA-3 are pure pyadamas implementations (uint64 arithmetic
  emulated with int64 masks), so large inputs are slower than CPython's C code
  while the results stay byte-identical; SHA-256 uses the native __pa_sha256
  runtime path and MD5/SHA-1 keep the pure implementation.
- SHAKE digest(length) / hexdigest(length) take the output length as in CPython;
  digest_size is 0.
"""

from typing import cast


_K_MD5 = [
    3614090360, 3905402710, 606105819, 3250441966,
    4118548399, 1200080426, 2821735955, 4249261313,
    1770035416, 2336552879, 4294925233, 2304563134,
    1804603682, 4254626195, 2792965006, 1236535329,
    4129170786, 3225465664, 643717713, 3921069994,
    3593408605, 38016083, 3634488961, 3889429448,
    568446438, 3275163606, 4107603335, 1163531501,
    2850285829, 4243563512, 1735328473, 2368359562,
    4294588738, 2272392833, 1839030562, 4259657740,
    2763975236, 1272893353, 4139469664, 3200236656,
    681279174, 3936430074, 3572445317, 76029189,
    3654602809, 3873151461, 530742520, 3299628645,
    4096336452, 1126891415, 2878612391, 4237533241,
    1700485571, 2399980690, 4293915773, 2240044497,
    1873313359, 4264355552, 2734768916, 1309151649,
    4149444226, 3174756917, 718787259, 3951481745,
]
_S_MD5 = [
    7, 12, 17, 22, 7, 12, 17, 22, 7, 12, 17, 22, 7, 12, 17, 22,
    5, 9, 14, 20, 5, 9, 14, 20, 5, 9, 14, 20, 5, 9, 14, 20,
    4, 11, 16, 23, 4, 11, 16, 23, 4, 11, 16, 23, 4, 11, 16, 23,
    6, 10, 15, 21, 6, 10, 15, 21, 6, 10, 15, 21, 6, 10, 15, 21,
]


def _rotl(x: int, s: int) -> int:
    x = x & 4294967295
    return ((x << s) | (x >> (32 - s))) & 4294967295


def _rotr(x: int, s: int) -> int:
    x = x & 4294967295
    return ((x >> s) | (x << (32 - s))) & 4294967295


def _le32(buf: list[int], off: int) -> int:
    return buf[off] | (buf[off + 1] << 8) | (buf[off + 2] << 16) | (buf[off + 3] << 24)


def _be32(buf: list[int], off: int) -> int:
    return (buf[off] << 24) | (buf[off + 1] << 16) | (buf[off + 2] << 8) | buf[off + 3]


def _le_words(hs: list[int]) -> bytes:
    out: list[int] = []
    for h in hs:
        j = 0
        while j < 4:
            out.append((h >> (8 * j)) & 255)
            j += 1
    return bytes(out)


def _be_words(hs: list[int]) -> bytes:
    out: list[int] = []
    for h in hs:
        j = 3
        while j >= 0:
            out.append((h >> (8 * j)) & 255)
            j -= 1
    return bytes(out)


def _pad(data: list[int], nbytes: int, little: bool) -> list[int]:
    """Append 0x80 and the length field; the padding rule is shared by MD5/SHA-1/SHA-256."""
    msg: list[int] = []
    for b in data:
        msg.append(b)
    bitlen = nbytes * 8
    msg.append(128)
    while len(msg) % 64 != 56:
        msg.append(0)
    i = 0
    if little:
        while i < 8:
            msg.append((bitlen >> (8 * i)) & 255)
            i += 1
    else:
        i = 7
        while i >= 0:
            msg.append((bitlen >> (8 * i)) & 255)
            i -= 1
    return msg


def _hexdigest(digest: bytes) -> str:
    """Convert a digest to lowercase hex (list[str] plus join; per-byte concatenation is quadratic)."""
    chars = "0123456789abcdef"
    parts: list[str] = []
    for b in digest:
        parts.append(chars[b >> 4])
        parts.append(chars[b & 15])
    return "".join(parts)


class Hash:
    """Common base class for digest objects (the static return type of new())."""
    name: str
    digest_size: int
    block_size: int
    _parts: list[bytes]

    def _flat(self) -> bytes:
        n = len(self._parts)
        if n == 0:
            return b""
        if n == 1:
            return self._parts[0]
        joined = b"".join(self._parts)
        self._parts = [joined]
        return joined

    def update(self, data: bytes) -> None:
        pass

    def digest(self) -> bytes:
        return b""

    def hexdigest(self) -> str:
        return ""

    def copy(self) -> "Hash":
        return self


class MD5(Hash):
    def __init__(self, data: bytes = b"", *, usedforsecurity: bool = True) -> None:
        self.name = "md5"
        self.digest_size = 16
        self.block_size = 64
        self.h0 = 1732584193
        self.h1 = 4023233417
        self.h2 = 2562383102
        self.h3 = 271733878
        self.data = []
        self.nbytes = 0
        self.update(data)

    def update(self, data: bytes) -> None:
        for b in data:
            self.data.append(b)
        self.nbytes += len(data)

    def digest(self) -> bytes:
        msg = _pad(self.data, self.nbytes, True)
        a0 = self.h0
        b0 = self.h1
        c0 = self.h2
        d0 = self.h3
        off = 0
        while off < len(msg):
            m: list[int] = []
            j = 0
            while j < 16:
                m.append(_le32(msg, off + j * 4))
                j += 1
            a = a0
            b = b0
            c = c0
            d = d0
            i = 0
            while i < 64:
                f = 0
                g = 0
                if i < 16:
                    f = (b & c) | ((~b) & d)
                    g = i
                elif i < 32:
                    f = (d & b) | ((~d) & c)
                    g = (5 * i + 1) % 16
                elif i < 48:
                    f = b ^ c ^ d
                    g = (3 * i + 5) % 16
                else:
                    f = c ^ (b | (~d))
                    g = (7 * i) % 16
                f = f & 4294967295
                tmp = d
                d = c
                c = b
                b = (b + _rotl((a + f + _K_MD5[i] + m[g]) & 4294967295, _S_MD5[i])) & 4294967295
                a = tmp
                i += 1
            a0 = (a0 + a) & 4294967295
            b0 = (b0 + b) & 4294967295
            c0 = (c0 + c) & 4294967295
            d0 = (d0 + d) & 4294967295
            off += 64
        return _le_words([a0, b0, c0, d0])

    def hexdigest(self) -> str:
        return _hexdigest(self.digest())

    def copy(self) -> "MD5":
        c = MD5()
        c.h0 = self.h0
        c.h1 = self.h1
        c.h2 = self.h2
        c.h3 = self.h3
        c.data = list(self.data)
        c.nbytes = self.nbytes
        return c


def md5(data: bytes = b"", *, usedforsecurity: bool = True) -> MD5:
    return MD5(data, usedforsecurity=usedforsecurity)


_K_SHA256 = [
    1116352408, 1899447441, 3049323471, 3921009573,
    961987163, 1508970993, 2453635748, 2870763221,
    3624381080, 310598401, 607225278, 1426881987,
    1925078388, 2162078206, 2614888103, 3248222580,
    3835390401, 4022224774, 264347078, 604807628,
    770255983, 1249150122, 1555081692, 1996064986,
    2554220882, 2821834349, 2952996808, 3210313671,
    3336571891, 3584528711, 113926993, 338241895,
    666307205, 773529912, 1294757372, 1396182291,
    1695183700, 1986661051, 2177026350, 2456956037,
    2730485921, 2820302411, 3259730800, 3345764771,
    3516065817, 3600352804, 4094571909, 275423344,
    430227734, 506948616, 659060556, 883997877,
    958139571, 1322822218, 1537002063, 1747873779,
    1955562222, 2024104815, 2227730452, 2361852424,
    2428436474, 2756734187, 3204031479, 3329325298,
]


class SHA1(Hash):
    def __init__(self, data: bytes = b"", *, usedforsecurity: bool = True) -> None:
        self.name = "sha1"
        self.digest_size = 20
        self.block_size = 64
        self.h0 = 1732584193
        self.h1 = 4023233417
        self.h2 = 2562383102
        self.h3 = 271733878
        self.h4 = 3285377520
        self.data = []
        self.nbytes = 0
        self.update(data)

    def update(self, data: bytes) -> None:
        for b in data:
            self.data.append(b)
        self.nbytes += len(data)

    def digest(self) -> bytes:
        msg = _pad(self.data, self.nbytes, False)
        h0 = self.h0
        h1 = self.h1
        h2 = self.h2
        h3 = self.h3
        h4 = self.h4
        off = 0
        while off < len(msg):
            w: list[int] = []
            j = 0
            while j < 16:
                w.append(_be32(msg, off + j * 4))
                j += 1
            while j < 80:
                w.append(_rotl(w[j - 3] ^ w[j - 8] ^ w[j - 14] ^ w[j - 16], 1))
                j += 1
            a = h0
            b = h1
            c = h2
            d = h3
            e = h4
            i = 0
            while i < 80:
                f = 0
                k = 0
                if i < 20:
                    f = (b & c) | ((~b) & d)
                    k = 1518500249
                elif i < 40:
                    f = b ^ c ^ d
                    k = 1859775393
                elif i < 60:
                    f = (b & c) | (b & d) | (c & d)
                    k = 2400959708
                else:
                    f = b ^ c ^ d
                    k = 3395469782
                f = f & 4294967295
                tmp = (_rotl(a, 5) + f + e + k + w[i]) & 4294967295
                e = d
                d = c
                c = _rotl(b, 30)
                b = a
                a = tmp
                i += 1
            h0 = (h0 + a) & 4294967295
            h1 = (h1 + b) & 4294967295
            h2 = (h2 + c) & 4294967295
            h3 = (h3 + d) & 4294967295
            h4 = (h4 + e) & 4294967295
            off += 64
        return _be_words([h0, h1, h2, h3, h4])

    def hexdigest(self) -> str:
        return _hexdigest(self.digest())

    def copy(self) -> "SHA1":
        c = SHA1()
        c.h0 = self.h0
        c.h1 = self.h1
        c.h2 = self.h2
        c.h3 = self.h3
        c.h4 = self.h4
        c.data = list(self.data)
        c.nbytes = self.nbytes
        return c


class SHA256(Hash):
    def __init__(self, data: bytes = b"", *, usedforsecurity: bool = True) -> None:
        # The digest is computed by the C intrinsic (__pa_sha256); this only
        # accumulates bytes.
        self.name = "sha256"
        self.digest_size = 32
        self.block_size = 64
        self._parts = []
        self.update(data)

    def update(self, data: bytes) -> None:
        if len(data) > 0:
            self._parts.append(data)

    def digest(self) -> bytes:
        return __pa_sha256(self._flat())

    def hexdigest(self) -> str:
        return __pa_sha256_hex(self._flat())

    def copy(self) -> "SHA256":
        c = SHA256()
        c._parts = list(self._parts)
        c.name = self.name
        c.digest_size = self.digest_size
        c.block_size = self.block_size
        return c


def sha1(data: bytes = b"", *, usedforsecurity: bool = True) -> SHA1:
    return SHA1(data, usedforsecurity=usedforsecurity)


def sha256(data: bytes = b"", *, usedforsecurity: bool = True) -> SHA256:
    return SHA256(data, usedforsecurity=usedforsecurity)


# SHA-224 / SHA-256 pure implementation (used by SHA-224; SHA-256 uses the native intrinsic)
_K_SHA256_PURE = [
    1116352408, 1899447441, 3049323471, 3921009573,
    961987163, 1508970993, 2453635748, 2870763221,
    3624381080, 310598401, 607225278, 1426881987,
    1925078388, 2162078206, 2614888103, 3248222580,
    3835390401, 4022224774, 264347078, 604807628,
    770255983, 1249150122, 1555081692, 1996064986,
    2554220882, 2821834349, 2952996808, 3210313671,
    3336571891, 3584528711, 113926993, 338241895,
    666307205, 773529912, 1294757372, 1396182291,
    1695183700, 1986661051, 2177026350, 2456956037,
    2730485921, 2820302411, 3259730800, 3345764771,
    3516065817, 3600352804, 4094571909, 275423344,
    430227734, 506948616, 659060556, 883997877,
    958139571, 1322822218, 1537002063, 1747873779,
    1955562222, 2024104815, 2227730452, 2361852424,
    2428436474, 2756734187, 3204031479, 3329325298,
]
_H_SHA224 = [3238371032, 914150663, 812702999, 4144912697, 4290775857, 1750603025, 1694076839, 3204075428]


def _sha256_words(data: bytes, iv: list[int], nwords: int) -> bytes:
    buf: list[int] = []
    for b in data:
        buf.append(b)
    msg: list[int] = _pad(buf, len(data), False)
    h: list[int] = []
    for v in iv:
        h.append(v)
    off = 0
    while off < len(msg):
        w: list[int] = []
        j = 0
        while j < 16:
            w.append(_be32(msg, off + j * 4))
            j += 1
        while j < 64:
            wj15 = w[j - 15]
            wj2 = w[j - 2]
            s0 = _rotr(wj15, 7) ^ _rotr(wj15, 18) ^ (wj15 >> 3)
            s1 = _rotr(wj2, 17) ^ _rotr(wj2, 19) ^ (wj2 >> 10)
            w.append((w[j - 16] + s0 + w[j - 7] + s1) & 4294967295)
            j += 1
        a = h[0]
        b = h[1]
        c = h[2]
        d = h[3]
        e = h[4]
        f = h[5]
        g = h[6]
        hh = h[7]
        i = 0
        while i < 64:
            S1 = _rotr(e, 6) ^ _rotr(e, 11) ^ _rotr(e, 25)
            ch = (e & f) ^ ((~e) & g)
            t1 = (hh + S1 + ch + _K_SHA256_PURE[i] + w[i]) & 4294967295
            S0 = _rotr(a, 2) ^ _rotr(a, 13) ^ _rotr(a, 22)
            maj = (a & b) ^ (a & c) ^ (b & c)
            t2 = (S0 + maj) & 4294967295
            hh = g
            g = f
            f = e
            e = (d + t1) & 4294967295
            d = c
            c = b
            b = a
            a = (t1 + t2) & 4294967295
            i += 1
        h[0] = (h[0] + a) & 4294967295
        h[1] = (h[1] + b) & 4294967295
        h[2] = (h[2] + c) & 4294967295
        h[3] = (h[3] + d) & 4294967295
        h[4] = (h[4] + e) & 4294967295
        h[5] = (h[5] + f) & 4294967295
        h[6] = (h[6] + g) & 4294967295
        h[7] = (h[7] + hh) & 4294967295
        off += 64
    full = _be_words(h)
    return full[:nwords * 4]


class SHA224(Hash):
    def __init__(self, data: bytes = b"", *, usedforsecurity: bool = True) -> None:
        self.name = "sha224"
        self.digest_size = 28
        self.block_size = 64
        self._parts = []
        self.update(data)

    def update(self, data: bytes) -> None:
        if len(data) > 0:
            self._parts.append(data)

    def digest(self) -> bytes:
        return _sha256_words(self._flat(), _H_SHA224, 7)

    def hexdigest(self) -> str:
        return _hexdigest(self.digest())

    def copy(self) -> "SHA224":
        c = SHA224()
        c._parts = list(self._parts)
        c.name = self.name
        c.digest_size = self.digest_size
        c.block_size = self.block_size
        return c


def sha224(data: bytes = b"", *, usedforsecurity: bool = True) -> SHA224:
    return SHA224(data, usedforsecurity=usedforsecurity)


# SHA-384 / SHA-512 (64-bit unsigned arithmetic emulated with int64 masks)
_M64 = 0xFFFFFFFFFFFFFFFF
_K_SHA512 = [
    4794697086780616226, 8158064640168781261, -5349999486874862801, -1606136188198331460,
    4131703408338449720, 6480981068601479193, -7908458776815382629, -6116909921290321640,
    -2880145864133508542, 1334009975649890238, 2608012711638119052, 6128411473006802146,
    8268148722764581231, -9160688886553864527, -7215885187991268811, -4495734319001033068,
    -1973867731355612462, -1171420211273849373, 1135362057144423861, 2597628984639134821,
    3308224258029322869, 5365058923640841347, 6679025012923562964, 8573033837759648693,
    -7476448914759557205, -6327057829258317296, -5763719355590565569, -4658551843659510044,
    -4116276920077217854, -3051310485924567259, 489312712824947311, 1452737877330783856,
    2861767655752347644, 3322285676063803686, 5560940570517711597, 5996557281743188959,
    7280758554555802590, 8532644243296465576, -9096487096722542874, -7894198246740708037,
    -6719396339535248540, -6333637450476146687, -4446306890439682159, -4076793802049405392,
    -3345356375505022440, -2983346525034927856, -860691631967231958, 1182934255886127544,
    1847814050463011016, 2177327727835720531, 2830643537854262169, 3796741975233480872,
    4115178125766777443, 5681478168544905931, 6601373596472566643, 7507060721942968483,
    8399075790359081724, 8693463985226723168, -8878714635349349518, -8302665154208450068,
    -8016688836872298968, -6606660893046293015, -4685533653050689259, -4147400797238176981,
    -3880063495543823972, -3348786107499101689, -1523767162380948706, -757361751448694408,
    500013540394364858, 748580250866718886, 1242879168328830382, 1977374033974150939,
    2944078676154940804, 3659926193048069267, 4368137639120453308, 4836135668995329356,
    5532061633213252278, 6448918945643986474, 6902733635092675308, 7801388544844847127,
]
_H_SHA512 = [7640891576956012808, -4942790177534073029, 4354685564936845355, -6534734903238641935, 5840696475078001361, -7276294671716946913, 2270897969802886507, 6620516959819538809]
_H_SHA384 = [-3766243637369397544, 7105036623409894663, -7973340178411365097, 1526699215303891257, 7436329637833083697, -8163818279084223215, -2662702644619276377, 5167115440072839076]


def _rotl64(x: int, n: int) -> int:
    y = x & _M64
    if n == 0:
        return y
    return ((y << n) | (y >> (64 - n))) & _M64


def _rotr64(x: int, n: int) -> int:
    y = x & _M64
    if n == 0:
        return y
    return ((y >> n) | (y << (64 - n))) & _M64


def _sha512_words(data: bytes, iv: list[int], nwords: int) -> bytes:
    msg: list[int] = []
    for b in data:
        msg.append(b)
    nbytes = len(data)
    msg.append(128)
    while len(msg) % 128 != 112:
        msg.append(0)
    k = 0
    while k < 8:
        msg.append(0)
        k += 1
    bitlen = nbytes * 8
    k = 7
    while k >= 0:
        msg.append((bitlen >> (8 * k)) & 255)
        k -= 1
    h: list[int] = []
    for v in iv:
        h.append(v)
    off = 0
    while off < len(msg):
        w: list[int] = []
        j = 0
        while j < 16:
            v = 0
            k = 0
            while k < 8:
                v = ((v << 8) | msg[off + j * 8 + k]) & _M64
                k += 1
            w.append(v)
            j += 1
        while j < 80:
            w15 = w[j - 15] & _M64
            w2 = w[j - 2] & _M64
            s0 = _rotr64(w15, 1) ^ _rotr64(w15, 8) ^ (w15 >> 7)
            s1 = _rotr64(w2, 19) ^ _rotr64(w2, 61) ^ (w2 >> 6)
            w.append((w[j - 16] + s0 + w[j - 7] + s1) & _M64)
            j += 1
        a = h[0]
        b = h[1]
        c = h[2]
        d = h[3]
        e = h[4]
        f = h[5]
        g = h[6]
        hh = h[7]
        i = 0
        while i < 80:
            S1 = _rotr64(e, 14) ^ _rotr64(e, 18) ^ _rotr64(e, 41)
            ch = (e & f) ^ (((~e) & _M64) & g)
            t1 = (hh + S1 + ch + _K_SHA512[i] + w[i]) & _M64
            S0 = _rotr64(a, 28) ^ _rotr64(a, 34) ^ _rotr64(a, 39)
            maj = (a & b) ^ (a & c) ^ (b & c)
            t2 = (S0 + maj) & _M64
            hh = g
            g = f
            f = e
            e = (d + t1) & _M64
            d = c
            c = b
            b = a
            a = (t1 + t2) & _M64
            i += 1
        h[0] = (h[0] + a) & _M64
        h[1] = (h[1] + b) & _M64
        h[2] = (h[2] + c) & _M64
        h[3] = (h[3] + d) & _M64
        h[4] = (h[4] + e) & _M64
        h[5] = (h[5] + f) & _M64
        h[6] = (h[6] + g) & _M64
        h[7] = (h[7] + hh) & _M64
        off += 128
    out: list[int] = []
    i = 0
    while i < nwords:
        v = h[i] & _M64
        k = 7
        while k >= 0:
            out.append((v >> (8 * k)) & 255)
            k -= 1
        i += 1
    return bytes(out)


class SHA384(Hash):
    def __init__(self, data: bytes = b"", *, usedforsecurity: bool = True) -> None:
        self.name = "sha384"
        self.digest_size = 48
        self.block_size = 128
        self._parts = []
        self.update(data)

    def update(self, data: bytes) -> None:
        if len(data) > 0:
            self._parts.append(data)

    def digest(self) -> bytes:
        return _sha512_words(self._flat(), _H_SHA384, 6)

    def hexdigest(self) -> str:
        return _hexdigest(self.digest())

    def copy(self) -> "SHA384":
        c = SHA384()
        c._parts = list(self._parts)
        c.name = self.name
        c.digest_size = self.digest_size
        c.block_size = self.block_size
        return c


class SHA512(Hash):
    def __init__(self, data: bytes = b"", *, usedforsecurity: bool = True) -> None:
        self.name = "sha512"
        self.digest_size = 64
        self.block_size = 128
        self._parts = []
        self.update(data)

    def update(self, data: bytes) -> None:
        if len(data) > 0:
            self._parts.append(data)

    def digest(self) -> bytes:
        return _sha512_words(self._flat(), _H_SHA512, 8)

    def hexdigest(self) -> str:
        return _hexdigest(self.digest())

    def copy(self) -> "SHA512":
        c = SHA512()
        c._parts = list(self._parts)
        c.name = self.name
        c.digest_size = self.digest_size
        c.block_size = self.block_size
        return c


def sha384(data: bytes = b"", *, usedforsecurity: bool = True) -> SHA384:
    return SHA384(data, usedforsecurity=usedforsecurity)


def sha512(data: bytes = b"", *, usedforsecurity: bool = True) -> SHA512:
    return SHA512(data, usedforsecurity=usedforsecurity)


# SHA-3 / SHAKE (Keccak-f[1600])
_ROT3 = [0, 1, 62, 28, 27, 36, 44, 6, 55, 20, 3, 10, 43, 25, 39, 41, 45, 15, 21, 8, 18, 2, 61, 56, 14]
_RC3 = [
    1, 32898, -9223372036854742902, -9223372034707259392,
    32907, 2147483649, -9223372034707259263, -9223372036854743031,
    138, 136, 2147516425, 2147483658,
    2147516555, -9223372036854775669, -9223372036854742903, -9223372036854743037,
    -9223372036854743038, -9223372036854775680, 32778, -9223372034707292150,
    -9223372034707259263, -9223372036854742912, 2147483649, -9223372034707259384,
]


def _zeros_int(n: int) -> list[int]:
    out: list[int] = []
    i = 0
    while i < n:
        out.append(0)
        i += 1
    return out


def _keccak_f(a: list[int]) -> None:
    rnd = 0
    while rnd < 24:
        c: list[int] = []
        x = 0
        while x < 5:
            c.append((a[x] ^ a[x + 5] ^ a[x + 10] ^ a[x + 15] ^ a[x + 20]) & _M64)
            x += 1
        d: list[int] = []
        x = 0
        while x < 5:
            prev = c[(x + 4) % 5]
            nxt = c[(x + 1) % 5]
            d.append((prev ^ _rotl64(nxt, 1)) & _M64)
            x += 1
        x = 0
        while x < 5:
            y = 0
            while y < 5:
                idx = x + 5 * y
                a[idx] = (a[idx] ^ d[x]) & _M64
                y += 1
            x += 1
        b: list[int] = _zeros_int(25)
        x = 0
        while x < 5:
            y = 0
            while y < 5:
                idx = x + 5 * y
                dst = y + 5 * ((2 * x + 3 * y) % 5)
                b[dst] = _rotl64(a[idx], _ROT3[idx])
                y += 1
            x += 1
        x = 0
        while x < 5:
            y = 0
            while y < 5:
                idx = x + 5 * y
                i1 = ((x + 1) % 5) + 5 * y
                i2 = ((x + 2) % 5) + 5 * y
                nb = ((~b[i1]) & _M64) & b[i2]
                a[idx] = (b[idx] ^ nb) & _M64
                y += 1
            x += 1
        a[0] = (a[0] ^ _RC3[rnd]) & _M64
        rnd += 1


def _keccak_state(data: bytes, rate: int, suffix: int) -> list[int]:
    st: list[int] = _zeros_int(25)
    pad: list[int] = []
    for b in data:
        pad.append(b)
    pad.append(suffix)
    while len(pad) % rate != 0:
        pad.append(0)
    pad[len(pad) - 1] = pad[len(pad) - 1] ^ 128
    lanes = rate // 8
    off = 0
    total = len(pad)
    while off < total:
        i = 0
        while i < lanes:
            v = 0
            k = 7
            base = off + i * 8
            while k >= 0:
                v = ((v << 8) | pad[base + k]) & _M64
                k -= 1
            st[i] = (st[i] ^ v) & _M64
            i += 1
        _keccak_f(st)
        off += rate
    return st


def _keccak_squeeze(st: list[int], rate: int, outlen: int) -> bytes:
    out: list[int] = []
    lanes = rate // 8
    produced = 0
    while produced < outlen:
        i = 0
        while i < lanes and produced < outlen:
            v = st[i] & _M64
            k = 0
            while k < 8 and produced < outlen:
                out.append((v >> (8 * k)) & 255)
                produced += 1
                k += 1
            i += 1
        if produced < outlen:
            _keccak_f(st)
    return bytes(out)


class SHA3_224(Hash):
    def __init__(self, data: bytes = b"", *, usedforsecurity: bool = True) -> None:
        self.name = "sha3_224"
        self.digest_size = 28
        self.block_size = 144
        self._parts = []
        self.update(data)

    def update(self, data: bytes) -> None:
        if len(data) > 0:
            self._parts.append(data)

    def digest(self) -> bytes:
        return _keccak_squeeze(_keccak_state(self._flat(), 144, 6), 144, 28)

    def hexdigest(self) -> str:
        return _hexdigest(self.digest())

    def copy(self) -> "SHA3_224":
        c = SHA3_224()
        c._parts = list(self._parts)
        c.name = self.name
        c.digest_size = self.digest_size
        c.block_size = self.block_size
        return c


class SHA3_256(Hash):
    def __init__(self, data: bytes = b"", *, usedforsecurity: bool = True) -> None:
        self.name = "sha3_256"
        self.digest_size = 32
        self.block_size = 136
        self._parts = []
        self.update(data)

    def update(self, data: bytes) -> None:
        if len(data) > 0:
            self._parts.append(data)

    def digest(self) -> bytes:
        return _keccak_squeeze(_keccak_state(self._flat(), 136, 6), 136, 32)

    def hexdigest(self) -> str:
        return _hexdigest(self.digest())

    def copy(self) -> "SHA3_256":
        c = SHA3_256()
        c._parts = list(self._parts)
        c.name = self.name
        c.digest_size = self.digest_size
        c.block_size = self.block_size
        return c


class SHA3_384(Hash):
    def __init__(self, data: bytes = b"", *, usedforsecurity: bool = True) -> None:
        self.name = "sha3_384"
        self.digest_size = 48
        self.block_size = 104
        self._parts = []
        self.update(data)

    def update(self, data: bytes) -> None:
        if len(data) > 0:
            self._parts.append(data)

    def digest(self) -> bytes:
        return _keccak_squeeze(_keccak_state(self._flat(), 104, 6), 104, 48)

    def hexdigest(self) -> str:
        return _hexdigest(self.digest())

    def copy(self) -> "SHA3_384":
        c = SHA3_384()
        c._parts = list(self._parts)
        c.name = self.name
        c.digest_size = self.digest_size
        c.block_size = self.block_size
        return c


class SHA3_512(Hash):
    def __init__(self, data: bytes = b"", *, usedforsecurity: bool = True) -> None:
        self.name = "sha3_512"
        self.digest_size = 64
        self.block_size = 72
        self._parts = []
        self.update(data)

    def update(self, data: bytes) -> None:
        if len(data) > 0:
            self._parts.append(data)

    def digest(self) -> bytes:
        return _keccak_squeeze(_keccak_state(self._flat(), 72, 6), 72, 64)

    def hexdigest(self) -> str:
        return _hexdigest(self.digest())

    def copy(self) -> "SHA3_512":
        c = SHA3_512()
        c._parts = list(self._parts)
        c.name = self.name
        c.digest_size = self.digest_size
        c.block_size = self.block_size
        return c


class SHAKE128(Hash):
    def __init__(self, data: bytes = b"", *, usedforsecurity: bool = True) -> None:
        self.name = "shake_128"
        self.digest_size = 0
        self.block_size = 168
        self._parts = []
        self.update(data)

    def update(self, data: bytes) -> None:
        if len(data) > 0:
            self._parts.append(data)

    def digest(self, length: int) -> bytes:
        if length < 0:
            raise ValueError("negative digest length")
        return _keccak_squeeze(_keccak_state(self._flat(), 168, 31), 168, length)

    def hexdigest(self, length: int) -> str:
        return _hexdigest(self.digest(length))

    def copy(self) -> "SHAKE128":
        c = SHAKE128()
        c._parts = list(self._parts)
        c.name = self.name
        c.digest_size = self.digest_size
        c.block_size = self.block_size
        return c


class SHAKE256(Hash):
    def __init__(self, data: bytes = b"", *, usedforsecurity: bool = True) -> None:
        self.name = "shake_256"
        self.digest_size = 0
        self.block_size = 136
        self._parts = []
        self.update(data)

    def update(self, data: bytes) -> None:
        if len(data) > 0:
            self._parts.append(data)

    def digest(self, length: int) -> bytes:
        if length < 0:
            raise ValueError("negative digest length")
        return _keccak_squeeze(_keccak_state(self._flat(), 136, 31), 136, length)

    def hexdigest(self, length: int) -> str:
        return _hexdigest(self.digest(length))

    def copy(self) -> "SHAKE256":
        c = SHAKE256()
        c._parts = list(self._parts)
        c.name = self.name
        c.digest_size = self.digest_size
        c.block_size = self.block_size
        return c


def sha3_224(data: bytes = b"", *, usedforsecurity: bool = True) -> SHA3_224:
    return SHA3_224(data, usedforsecurity=usedforsecurity)


def sha3_256(data: bytes = b"", *, usedforsecurity: bool = True) -> SHA3_256:
    return SHA3_256(data, usedforsecurity=usedforsecurity)


def sha3_384(data: bytes = b"", *, usedforsecurity: bool = True) -> SHA3_384:
    return SHA3_384(data, usedforsecurity=usedforsecurity)


def sha3_512(data: bytes = b"", *, usedforsecurity: bool = True) -> SHA3_512:
    return SHA3_512(data, usedforsecurity=usedforsecurity)


def shake_128(data: bytes = b"", *, usedforsecurity: bool = True) -> SHAKE128:
    return SHAKE128(data, usedforsecurity=usedforsecurity)


def shake_256(data: bytes = b"", *, usedforsecurity: bool = True) -> SHAKE256:
    return SHAKE256(data, usedforsecurity=usedforsecurity)


algorithms_guaranteed = set([
    "md5", "sha1", "sha224", "sha256", "sha384", "sha512",
    "sha3_224", "sha3_256", "sha3_384", "sha3_512", "shake_128", "shake_256",
])
algorithms_available = set([
    "md5", "sha1", "sha224", "sha256", "sha384", "sha512",
    "sha3_224", "sha3_256", "sha3_384", "sha3_512", "shake_128", "shake_256",
])


def new(name: str, data: bytes = b"", *, usedforsecurity: bool = True) -> Hash:
    compact = name.lower().replace("-", "").replace("_", "")
    if compact == "md5":
        return md5(data, usedforsecurity=usedforsecurity)
    if compact == "sha1":
        return sha1(data, usedforsecurity=usedforsecurity)
    if compact == "sha224":
        return sha224(data, usedforsecurity=usedforsecurity)
    if compact == "sha256":
        return sha256(data, usedforsecurity=usedforsecurity)
    if compact == "sha384":
        return sha384(data, usedforsecurity=usedforsecurity)
    if compact == "sha512":
        return sha512(data, usedforsecurity=usedforsecurity)
    if compact == "sha3224":
        return sha3_224(data, usedforsecurity=usedforsecurity)
    if compact == "sha3256":
        return sha3_256(data, usedforsecurity=usedforsecurity)
    if compact == "sha3384":
        return sha3_384(data, usedforsecurity=usedforsecurity)
    if compact == "sha3512":
        return sha3_512(data, usedforsecurity=usedforsecurity)
    if compact == "shake128":
        return shake_128(data, usedforsecurity=usedforsecurity)
    if compact == "shake256":
        return shake_256(data, usedforsecurity=usedforsecurity)
    raise ValueError("unsupported hash type " + name)


def file_digest(fileobj: object, digest: object, *, _bufsize: int = 262144) -> Hash:
    h: Hash
    if isinstance(digest, str):
        h = new(cast(str, digest))
    else:
        created = digest()
        h = cast(Hash, created)
    while True:
        raw = fileobj.read(_bufsize)
        chunk: bytes = cast(bytes, raw)
        if isinstance(chunk, str):
            raise TypeError("file must be opened in binary mode, not text mode")
        if len(chunk) == 0:
            break
        h.update(chunk)
    return h


def _hmac_raw(name: str, key: bytes, msg: bytes) -> bytes:
    h = new(name)
    bs = h.block_size
    k = key
    if len(k) > bs:
        k = new(name, k).digest()
    if len(k) < bs:
        k = k + bytes(bs - len(k))
    ipad: list[int] = []
    opad: list[int] = []
    for b in k:
        ipad.append(b ^ 54)
        opad.append(b ^ 92)
    inner = new(name, bytes(ipad) + msg).digest()
    return new(name, bytes(opad) + inner).digest()


def pbkdf2_hmac(hash_name: str, password: bytes, salt: bytes, iterations: int,
                dklen: object = None) -> bytes:
    if iterations < 1:
        raise ValueError("iteration value must be greater than 0")
    probe = new(hash_name)
    dsize = probe.digest_size
    outlen = dsize
    if not (dklen is None):
        outlen = cast(int, dklen)
    if outlen <= 0:
        raise ValueError("key length must be greater than 0")
    blocks = (outlen + dsize - 1) // dsize
    parts: list[bytes] = []
    b = 1
    while b <= blocks:
        be = bytes([(b >> 24) & 255, (b >> 16) & 255, (b >> 8) & 255, b & 255])
        u = _hmac_raw(hash_name, password, salt + be)
        t: list[int] = []
        for x in u:
            t.append(x)
        i = 1
        while i < iterations:
            u = _hmac_raw(hash_name, password, u)
            j = 0
            while j < len(t):
                t[j] = t[j] ^ u[j]
                j += 1
            i += 1
        parts.append(bytes(t))
        b += 1
    full = b"".join(parts)
    return full[:outlen]
