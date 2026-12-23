# P36 memoized recursion: N independent Fib(25) memo tables.
# The final table is hashed in ascending key order; total is the aggregate.
N = 780000
FNV_OFFSET = 2166136261
FNV_PRIME = 16777619
MASK = 4294967295

def fnv_int(h: int, value: int) -> int:
    text = str(value) + "\n"
    for i in range(len(text)):
        h = (h ^ ord(text[i])) * FNV_PRIME & MASK
    return h

def hex16(value: int) -> str:
    text = hex(value)[2:]
    while len(text) < 8:
        text = "0" + text
    return text

def fib_memo(n: int, memo: dict[int, int]) -> int:
    if n < 2:
        return n
    if n in memo:
        return memo[n]
    value = fib_memo(n - 1, memo) + fib_memo(n - 2, memo)
    memo[n] = value
    return value

total = 0
last_memo = {}
for _ in range(N):
    memo = {}
    total += fib_memo(25, memo)
    last_memo = memo

digest = FNV_OFFSET
for key in range(26):
    value = key if key < 2 else last_memo[key]
    digest = fnv_int(digest, value)

print("P36_MEMO")
print("N=" + str(N))
print("total=" + str(total))
print("memo_hash=" + hex16(digest))
print("")
