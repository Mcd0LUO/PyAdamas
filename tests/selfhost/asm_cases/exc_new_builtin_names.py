# R60 cov-exc2：补全的内建异常名（BlockingIOError/BrokenPipeError/Warning/...）
# 在 raise/except/isinstance 的口径（运行期父子链，stage0 is_exception_name 全表）。
try:
    raise BlockingIOError("busy")
except OSError as e:
    print("os", str(e))

try:
    raise BrokenPipeError("pipe")
except ConnectionError as e:
    print("conn", str(e))

try:
    raise UnboundLocalError("u")
except NameError as e:
    print("name", str(e))

try:
    raise Warning("w")
except Exception as e:
    print("warn", str(e))

try:
    raise BufferError("b")
except Exception as e:
    print("buf", str(e))

try:
    raise SystemError("s")
except Exception as e:
    print("sys", str(e))

try:
    raise InterruptedError("i")
except OSError as e:
    print("intr", str(e))

print(isinstance(BlockingIOError("x"), OSError))
print(isinstance(BrokenPipeError("x"), OSError))
