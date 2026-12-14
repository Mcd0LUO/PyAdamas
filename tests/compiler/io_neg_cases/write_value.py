# R33 io 负例：file.write() 的返回值（CPython=字符数，runtime=字节数）不复刻 -> fail-closed
f = open("/tmp/io_neg_write.txt", "w")
n: int = f.write("a")
f.close()
print(n)
