# unsupported: byteorder must be a literal
big = "little"
print((256).to_bytes(2, big))
