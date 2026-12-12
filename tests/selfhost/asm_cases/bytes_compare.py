# R57 T-COV：bytes 的 ==/!=（IR 同为 cmp.*，后端 pa_bytes_eq 比较内容）。
a = bytes([1, 2, 3])
b = bytes([1, 2, 3])
c = bytes([1, 2])
print(a == b, a != b, a == c, a != c)
