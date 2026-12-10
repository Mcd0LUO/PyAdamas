# R33 io 负例：read(size) 的码点/字节口径未建模 -> fail-closed
f = open("/tmp/io_neg_read.txt", "r")
s: str = f.read(3)
f.close()
print(s)
