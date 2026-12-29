print(chr(65), chr(0xE9), chr(0x4E2D), chr(0x1F600))
print(ord(chr(0x1F600)), ord(chr(0x10000)), ord(chr(0xFFFF)))
print(str(0), str(9), str(999), str(-1), str(-999), str(123456789))
print(str(True), str(False))
print(len(str(2 ** 60)), str(2 ** 60))
s = ""
for c in range(0x1F600, 0x1F620):
    s += chr(c)
print(len(s), ord(s[0]), ord(s[-1]))
print([chr(0x80 + i) for i in range(5)])
