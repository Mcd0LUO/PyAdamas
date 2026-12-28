# CPython oracle for P1-2b integer list equality and membership fast paths.
empty: list[int] = []
print(empty == [], 1 in empty)

short_a: list[int] = [1, 2, 3, 4, 5, 6, 7]
short_b: list[int] = [1, 2, 3, 4, 5, 6, 7]
short_c: list[int] = [1, 2, 3, 4, 5, 6, 8]
print(short_a == short_b, short_a == short_c, 7 in short_a, 8 in short_a)

a: list[int] = [0, -1, 2, 3, -9223372036854775808, 5, 6, 9223372036854775807]
b: list[int] = [0, -1, 2, 3, -9223372036854775808, 5, 6, 9223372036854775807]
c: list[int] = [0, -1, 2, 3, -9223372036854775808, 5, 6, 999]
d: list[int] = [0, -1, 2]
print(a == b, a == c, a == d)
print(0 in a, -9223372036854775808 in a, 9223372036854775807 in a, 42 in a)

# Fallback paths for float, str, and nested lists.
fa: list[float] = [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0]
fb: list[float] = [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0]
print(fa == fb, 8.0 in fa, 9.0 in fa)

sa: list[str] = ["a", "b", "c", "d", "e", "f", "g", "h"]
sb: list[str] = ["a", "b", "c", "d", "e", "f", "g", "h"]
print(sa == sb, "h" in sa, "z" in sa)

na: list[list[int]] = [[1, 2], [3, 4], [5, 6], [7, 8], [9, 10], [11, 12], [13, 14], [15, 16]]
nb: list[list[int]] = [[1, 2], [3, 4], [5, 6], [7, 8], [9, 10], [11, 12], [13, 14], [15, 16]]
print(na == nb)
