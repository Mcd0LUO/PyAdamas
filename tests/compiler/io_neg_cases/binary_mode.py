# R33 io 负例：'b' 二进制模式（bytes 类型）不在子集 -> fail-closed
f = open("/tmp/io_neg_bin.txt", "rb")
s: str = f.read()
f.close()
print(s)
