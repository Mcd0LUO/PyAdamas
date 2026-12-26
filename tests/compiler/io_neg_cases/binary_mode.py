# io negative case: 'b' binary mode (bytes type) outside the subset -> fail closed
f = open("/tmp/io_neg_bin.txt", "rb")
s: str = f.read()
f.close()
print(s)
