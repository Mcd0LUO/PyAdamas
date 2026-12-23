# P36 struct/tuple sort: N independent 500-record LCG datasets.
# The complete final table is printed; every sorted row is also hashed.
N = 15600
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

def make_records(seed: int):
    out = []
    x = seed
    for _ in range(500):
        x = (x * 1103515245 + 12345) % MOD
        a = x % 1000
        x = (x * 1103515245 + 12345) % MOD
        b = x % 1000
        out.append((a, b, a + b))
    return out

total = 0
digest = FNV_OFFSET
last = []
for seed in range(N):
    records = make_records(seed)
    records.sort()
    last = records
    for a, b, c in records:
        total += c
        digest = fnv_text(digest, str(a) + "," + str(b) + "," + str(c) + "\n")

print("P36_SORT")
print("N=" + str(N))
print("sum=" + str(total))
print("record_hash=" + hex16(digest))
print("last_count=" + str(len(last)))
for a, b, c in last:
    print(str(a) + "," + str(b) + "," + str(c))
print("")
