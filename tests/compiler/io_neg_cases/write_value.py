# io negative case: file.write() return value (CPython=chars, runtime=bytes) not replicated -> fail closed
f = open("/tmp/io_neg_write.txt", "w")
n: int = f.write("a")
f.close()
print(n)
