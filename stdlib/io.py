"""io —— 内存文本/二进制流（P4 块2，纯 pyadamas 源码）。

StringIO/BytesIO 实现 file 协议面（read/readline/readlines/write/
writelines/seek/tell/truncate/flush/close/getvalue + closed 属性 +
with 协议）。门控 PYADAMAS_LANG_GAPS=1 时 file 标注收 FileLike
（有 read/write 方法面的类实例），csv.writer/reader 等经运行期
pa_filelike_* 分派直接收 StringIO/BytesIO。

补充导出：SEEK_SET/SEEK_CUR/SEEK_END、DEFAULT_BUFFER_SIZE、
UnsupportedOperation（StringIO/BytesIO 的 fileno() 抛它，isatty() 返回
False）。BytesIO 的 seek 允许非零相对偏移（与 CPython 二进制流一致）；
StringIO 仍按 CPython 文本内存流口径拒绝非零 cur/end 相对寻址。

语义边界（轻量标尺）：
- pa 的 str/bytes 是不可变码点序列：write 用切片拼接重建缓冲，
  O(n) 每次写入（CPython 是摊销 O(1)）；功能口径一致。
- bytes 与 str 共用运行期表示，但类型检查器会拦：BytesIO.write(str)
  在 PA 是编译期错误（expected bytes, got str），CPython 是运行期
  TypeError；两者都不接受，只是报错时机不同。
- 不支持 detach/getbuffer/readinto（pa 没有可写缓冲原语）。
- truncate(size) 用内部哨兵默认值区分「省略」与「显式负参」：
  truncate() 用当前 pos、truncate(-1) 抛 ValueError（同 CPython）。
- newline 参数不做翻译（StringIO 默认 newline="\n" 口径：写入原样，
  读取按 \n 分行；CPython 的 \r\n 翻译不做）。
"""


SEEK_SET: int = 0
SEEK_CUR: int = 1
SEEK_END: int = 2
DEFAULT_BUFFER_SIZE: int = 8192


class UnsupportedOperation(OSError, ValueError):
    pass


class StringIO:
    """文本内存流。初始值可选；write 从当前 pos 覆盖/追加。"""

    _buf: str
    _pos: int
    _closed: bool

    def __init__(self, initial_value: str = "") -> None:
        self._buf = initial_value
        self._pos = 0
        self._closed = False

    def _check(self) -> None:
        if self._closed:
            raise ValueError("I/O operation on closed file")

    @property
    def closed(self) -> bool:
        return self._closed

    def read(self, size: int = -1) -> str:
        self._check()
        n: int = len(self._buf)
        if self._pos >= n:
            return ""
        end: int = n
        if size >= 0 and self._pos + size < n:
            end = self._pos + size
        s: str = self._buf[self._pos:end]
        self._pos = end
        return s

    # 0.952：**迭代**（`for line in io.StringIO(text)`）。
    #
    # CPython 的 IOBase 用「`__iter__` 返回 self + `__next__` = readline」的经典迭代器
    # 协议，而 PyAdamas 的降级层目前只支持「`__iter__` 返回内建容器或生成器」
    # （返回 self 会被 stmt_for.cpp 的类分支拒绝，见 docs/archive/next-round-plan.md §2.7
    # 的方案 A 施工图）。
    #
    # 所以这里写成**生成器方法**：语义等价（逐行产出、读完即止），今天就能工作。
    # 代价是 `iter(sio)` 返回生成器对象而不是 sio 本身（`iter(x) is x` 不成立），
    # 等方案 A 落地后可切回返回 self 的版本。
    # 0.952：迭代器协议（CPython 的 IOBase 形状）——`__iter__` 返回 self、
    # `__next__` = readline（空串表示结束）。
    #
    # 0.952 之前降级层只支持「`__iter__` 返回内建容器/生成器」，所以这里曾写成
    # 生成器方法止损；用户类迭代器协议（`lower_for_iter_class`）落地后改回正统形态，
    # 这样 `iter(sio) is sio` 也成立。
    def __iter__(self):
        return self

    def __next__(self) -> str:
        self._check()
        line: str = self.readline()
        if len(line) == 0:
            raise StopIteration()
        return line

    def readline(self, size: int = -1) -> str:
        self._check()
        n: int = len(self._buf)
        if self._pos >= n:
            return ""
        nl: int = self._buf.find("\n", self._pos)
        end: int = n
        if nl >= 0:
            end = nl + 1
        if size >= 0 and self._pos + size < end:
            end = self._pos + size
        s: str = self._buf[self._pos:end]
        self._pos = end
        return s

    def readlines(self, hint: int = -1) -> list[str]:
        self._check()
        out: list[str] = []
        total: int = 0
        while True:
            line: str = self.readline()
            if len(line) == 0:
                break
            out.append(line)
            total += len(line)
            if hint >= 0 and total >= hint:
                break
        return out

    def write(self, s: str) -> int:
        self._check()
        n: int = len(s)
        if n == 0:
            return 0
        buf: str = self._buf
        bl: int = len(buf)
        if self._pos > bl:
            buf = buf + "\x00" * (self._pos - bl)
            bl = self._pos
        if self._pos >= bl:
            self._buf = buf + s
        else:
            end: int = self._pos + n
            if end > bl:
                end = bl
            self._buf = buf[:self._pos] + s + buf[end:]
        self._pos += n
        return n

    def writelines(self, lines: list[str]) -> None:
        self._check()
        for line in lines:
            self.write(line)

    def seek(self, offset: int, whence: int = 0) -> int:
        self._check()
        # CPython StringIO/BytesIO 口径：whence 1/2 只接受 offset 0
        # （非零 cur/end 相对寻址报 OSError，消息逐字一致）。
        if whence != 0 and whence != 1 and whence != 2:
            raise ValueError("Invalid whence (" + str(whence) + ", should be 0, 1 or 2)")
        if whence != 0 and offset != 0:
            raise OSError("Can't do nonzero cur-relative seeks")
        base: int = 0
        if whence == 1:
            base = self._pos
        elif whence == 2:
            base = len(self._buf)
        p: int = base + offset
        if p < 0:
            raise ValueError("Negative seek position " + str(p))
        self._pos = p
        return p

    def tell(self) -> int:
        self._check()
        return self._pos

    def truncate(self, size: int = -2147483648) -> int:
        self._check()
        s: int = size
        if size == -2147483648:
            s = self._pos
        if s < 0:
            raise ValueError("Negative size value " + str(s))
        if s < len(self._buf):
            self._buf = self._buf[:s]
        return s

    def readable(self) -> bool:
        self._check()
        return True

    def writable(self) -> bool:
        self._check()
        return True

    def seekable(self) -> bool:
        self._check()
        return True

    def isatty(self) -> bool:
        self._check()
        return False

    def fileno(self) -> int:
        self._check()
        raise UnsupportedOperation("fileno")

    def flush(self) -> None:
        self._check()

    def close(self) -> None:
        self._closed = True

    def getvalue(self) -> str:
        self._check()
        return self._buf

    def __enter__(self) -> StringIO:
        return self

    def __exit__(self, et: Any, ev: Any, tb: Any) -> bool:
        self.close()
        return False


class BytesIO:
    """二进制内存流。与 StringIO 同口径，缓冲是 bytes。"""

    _buf: bytes
    _pos: int
    _closed: bool

    def __init__(self, initial_value: bytes = b"") -> None:
        self._buf = initial_value
        self._pos = 0
        self._closed = False

    def _check(self) -> None:
        if self._closed:
            raise ValueError("I/O operation on closed file")

    @property
    def closed(self) -> bool:
        return self._closed

    def read(self, size: int = -1) -> bytes:
        self._check()
        n: int = len(self._buf)
        if self._pos >= n:
            return b""
        end: int = n
        if size >= 0 and self._pos + size < n:
            end = self._pos + size
        s: bytes = self._buf[self._pos:end]
        self._pos = end
        return s

    def readline(self, size: int = -1) -> bytes:
        self._check()
        n: int = len(self._buf)
        if self._pos >= n:
            return b""
        nl: int = self._buf.find(b"\n", self._pos)
        end: int = n
        if nl >= 0:
            end = nl + 1
        if size >= 0 and self._pos + size < end:
            end = self._pos + size
        s: bytes = self._buf[self._pos:end]
        self._pos = end
        return s

    def readlines(self, hint: int = -1) -> list[bytes]:
        self._check()
        out: list[bytes] = []
        total: int = 0
        while True:
            line: bytes = self.readline()
            if len(line) == 0:
                break
            out.append(line)
            total += len(line)
            if hint >= 0 and total >= hint:
                break
        return out

    def write(self, s: bytes) -> int:
        self._check()
        n: int = len(s)
        if n == 0:
            return 0
        buf: bytes = self._buf
        bl: int = len(buf)
        if self._pos > bl:
            buf = buf + b"\x00" * (self._pos - bl)
            bl = self._pos
        if self._pos >= bl:
            self._buf = buf + s
        else:
            end: int = self._pos + n
            if end > bl:
                end = bl
            self._buf = buf[:self._pos] + s + buf[end:]
        self._pos += n
        return n

    def writelines(self, lines: list[bytes]) -> None:
        self._check()
        for line in lines:
            self.write(line)

    def seek(self, offset: int, whence: int = 0) -> int:
        self._check()
        # CPython BytesIO 是二进制流：whence 0/1/2 都支持任意偏移。
        if whence != 0 and whence != 1 and whence != 2:
            raise ValueError("Invalid whence (" + str(whence) + ", should be 0, 1 or 2)")
        base: int = 0
        if whence == 1:
            base = self._pos
        elif whence == 2:
            base = len(self._buf)
        p: int = base + offset
        if p < 0:
            raise ValueError("Negative seek position " + str(p))
        self._pos = p
        return p

    def tell(self) -> int:
        self._check()
        return self._pos

    def truncate(self, size: int = -2147483648) -> int:
        self._check()
        s: int = size
        if size == -2147483648:
            s = self._pos
        if s < 0:
            raise ValueError("Negative size value " + str(s))
        if s < len(self._buf):
            self._buf = self._buf[:s]
        return s

    def readable(self) -> bool:
        self._check()
        return True

    def writable(self) -> bool:
        self._check()
        return True

    def seekable(self) -> bool:
        self._check()
        return True

    def isatty(self) -> bool:
        self._check()
        return False

    def fileno(self) -> int:
        self._check()
        raise UnsupportedOperation("fileno")

    def flush(self) -> None:
        self._check()

    def close(self) -> None:
        self._closed = True

    def getvalue(self) -> bytes:
        self._check()
        return self._buf

    def __enter__(self) -> BytesIO:
        return self

    def __exit__(self, et: Any, ev: Any, tb: Any) -> bool:
        self.close()
        return False