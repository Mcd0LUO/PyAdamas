# io negative case: read(size) codepoint/byte semantics not modeled -> fail closed
f = open("/tmp/io_neg_read.txt", "r")
s: str = f.read(3)
f.close()
print(s)
