"""codecs 的 PyAdamas 薄包装（纯 .py）。

提供 encode(s, encoding="utf-8", errors="strict") /
decode(b, encoding="utf-8", errors="strict")、常用 BOM 字节常量；底层用
str.encode / bytes.decode / bytes.decode。

与 CPython 的差异：
- 不做编码名规范化（CPython codecs.encode 支持别名查找如 "utf8"/"UTF-8"，
  底层 str.encode 也支持常见别名；生僻别名/自定义 codec 不支持）。
- 没有 CodecInfo / register / lookup / open / IncrementalEncoder 等。
- bytes 只覆盖与 CPython bytes 共用的表示；非 ASCII 码点走 PA 的
  str <-> bytes 转换语义（见 docs/compatibility.md）。
- errors 参数透传给底层 encode/decode（PA 支持 "strict"/"ignore"/"replace"
  中运行期实现覆盖的部分；与 CPython 逐字节行为以底层为准）。
"""

# 用 bytes([...]) + 注解构造非 ASCII 字节常量（模块常量表可建模类型，且
# 避免把 >0x7f 的字节字面量内联进调用方源码时的前端限制）。
BOM: bytes = bytes([255, 254])
BOM_UTF8: bytes = bytes([239, 187, 191])
BOM_UTF16: bytes = bytes([255, 254])
BOM_UTF16_LE: bytes = bytes([255, 254])
BOM_UTF16_BE: bytes = bytes([254, 255])
BOM_UTF32: bytes = bytes([255, 254, 0, 0])
BOM_UTF32_LE: bytes = bytes([255, 254, 0, 0])
BOM_UTF32_BE: bytes = bytes([0, 0, 254, 255])


def encode(s: str, encoding: str = "utf-8", errors: str = "strict") -> bytes:
    """等价于 CPython codecs.encode(s, encoding, errors)。"""
    return s.encode(encoding, errors)


def decode(b: bytes, encoding: str = "utf-8", errors: str = "strict") -> str:
    """等价于 CPython codecs.decode(b, encoding, errors)。"""
    return b.decode(encoding, errors)
