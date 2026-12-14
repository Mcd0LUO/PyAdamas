# R60：生成器体内遍历 str 并 yield（序列与长度/游标落帧槽）
def chars(s: str):
    for ch in s:
        yield ch

def count_chars(s: str) -> int:
    c: int = 0
    for ch in chars(s):
        c += 1
    return c

print(count_chars("abcd"))
