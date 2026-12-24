# P36 string build/transform: each iteration creates 60 deterministic ASCII
# digits using the same LCG, joins one character per list element, then copies
# the line while replacing '0' with '_'.  All transformed bytes are hashed.
N = 220000
FNV_OFFSET = 2166136261
FNV_PRIME = 16777619
MASK = 4294967295
MOD = 2147483648

def fnv_text(h: int, text: str) -> int:
    for i in range(len(text)):
        h = (h ^ ord(text[i])) * FNV_PRIME & MASK
    return h

def hex16(value: int) -> str:
    text = hex(value)[2:]
    while len(text) < 8:
        text = "0" + text
    return text

total_len = 0
content_hash = FNV_OFFSET
last_line = ""

for seed in range(N):
    x = seed
    parts = []
    for _ in range(60):
        x = (x * 1103515245 + 12345) % MOD
        parts.append(str(x % 10))
    line = "".join(parts)

    out = []
    for i in range(len(line)):
        ch = line[i]
        if ch == "0":
            out.append("_")
        else:
            out.append(ch)
    transformed = "".join(out)

    total_len += len(transformed)
    content_hash = fnv_text(content_hash, transformed + "\n")
    last_line = transformed

print("P36_STRING")
print("N=" + str(N))
print("total_len=" + str(total_len))
print("content_hash=" + hex16(content_hash))
print("last_len=" + str(len(last_line)))
print("last_line=" + last_line)
print("")
