# base64 解码默认跳过字母表外字符（对齐 CPython validate=False）
#
# 缺陷：`base64.b64decode(b'YQ==\n')` 抛 ValueError: invalid base64 character。
# 从文件 / PEM / HTTP 头读出来的 base64 **必然带换行**，所以这条实际触发率
# 极高 —— 等于 base64 解码在真实用法下基本不可用。
#
# CPython 文档：validate=False（默认）时「neither in the normal base-64
# alphabet nor the alternative alphabet are discarded prior to the padding
# check」。实测：
#   b64decode(b'YQ==\n')   → b'a'
#   b64decode(b'Y Q = =')  → b'a'
#   b64decode(b'!!!')      → b''（全部丢弃）
#   b64decode(b'a')        → Error: number of data characters (1) cannot be
#                            1 more than a multiple of 4
#
# 修法：字母表外字符 `continue`（丢弃），并对 `ndata % 4 == 1` 报同款错误。

import base64

print(base64.b64decode(b'YQ=='))
print(base64.b64decode(b'YQ==\n'))
print(base64.b64decode(b'Y Q = ='))
print(base64.b64decode(b'aGVsbG8=\n'))
print(base64.b64decode(b'!!!'))
print(base64.b64encode(b'hello'))
print(base64.b64decode(base64.b64encode(b'roundtrip')))

# --- expect ---
# b'a'
# b'a'
# b'a'
# b'hello'
# b''
# b'aGVsbG8='
# b'roundtrip'
