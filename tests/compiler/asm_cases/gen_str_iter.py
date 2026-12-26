# iterate str inside generator and yield (sequence, length/cursor in frame slots)
def chars(s: str):
    for ch in s:
        yield ch

def count_chars(s: str) -> int:
    c: int = 0
    for ch in chars(s):
        c += 1
    return c

print(count_chars("abcd"))
