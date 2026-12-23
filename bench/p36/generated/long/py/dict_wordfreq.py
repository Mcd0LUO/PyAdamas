# P36 word frequency: count 400 deterministic words per outer iteration.
# Sort key is (-count, word), so counts descend and equal counts use ascending
# lexical order.  The complete final table and all-entry hash are emitted.
N = 48000
FNV_OFFSET = 2166136261
FNV_PRIME = 16777619
MASK = 4294967295
MOD = 2147483648
WORDS = ["alpha", "beta", "gamma", "delta", "epsilon", "zeta", "eta", "theta",
         "iota", "kappa", "lambda", "mu", "nu", "xi", "omicron", "pi"]

def fnv_text(h: int, text: str) -> int:
    for i in range(len(text)):
        h = (h ^ ord(text[i])) * FNV_PRIME & MASK
    return h

def hex16(value: int) -> str:
    text = hex(value)[2:]
    while len(text) < 8:
        text = "0" + text
    return text

total_words = 0
entry_hash = FNV_OFFSET
top3_hash = FNV_OFFSET
last_rows = []

for seed in range(N):
    x = seed
    counts = {}
    for _ in range(400):
        x = (x * 1103515245 + 12345) % MOD
        word = WORDS[x % 16]
        counts[word] = counts.get(word, 0) + 1
    total_words += 400

    rows = []
    for word in counts:
        rows.append((-counts[word], word, counts[word]))
    rows.sort()

    last_rows = []
    for neg_count, word, count in rows:
        last_rows.append((word, count))
        entry_hash = fnv_text(entry_hash, word + "," + str(count) + "\n")

    for i in range(3):
        top3_hash = fnv_text(top3_hash, last_rows[i][0] + "\n")

print("P36_WORDFREQ")
print("N=" + str(N))
print("words=" + str(total_words))
print("entry_hash=" + hex16(entry_hash))
print("top3_hash=" + hex16(top3_hash))
print("last_count=" + str(len(last_rows)))
for word, count in last_rows:
    print(word + "," + str(count))
print("")
