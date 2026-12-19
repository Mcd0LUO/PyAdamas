# `bytes.hex()`（0.952）。
#
# 与 swapcase / partition 同类：类型检查早就放行，降级一直漏了。
# 实现：新增 `RtFn::BytesHex` + 运行期 `pa_bytes_hex`（每字节两位小写十六进制）。
print(b'abc'.hex())
print(b''.hex())
print(bytes([0, 1, 255]).hex())
print(b'Hello, World!'.hex())

# 与 decode 往返
print(bytes([104, 105]).hex(), bytes([104, 105]).decode())

# --- expect ---
# 616263
# 
# 0001ff
# 48656c6c6f2c20576f726c6421
# 6869 hi
