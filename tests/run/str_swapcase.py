# str.swapcase()（0.952）。
#
# 类型检查早就放行（`call_method_table` 里有），但降级一直报
# `str method 'swapcase' is not supported by the code generator yet` ——
# 名字表与实现不一致。
#
# 实现：新增 `StrOp::SwapCase` + 运行期 case（与 capitalize/title 同口径：
# 只改 ASCII 字节，多字节序列原样保留，所以不会破坏 UTF-8）。
print('Hello'.swapcase())
print('aBcD'.swapcase())
print('Hello World'.swapcase())
print('abc'.swapcase())
print('ABC'.swapcase())
print(''.swapcase())
print('123!@#'.swapcase())

# --- expect ---
# hELLO
# AbCd
# hELLO wORLD
# ABC
# abc
# 
# 123!@#
