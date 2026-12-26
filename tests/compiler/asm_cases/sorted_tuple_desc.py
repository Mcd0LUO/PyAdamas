# sorted(list[tuple[...]]) -- pa_sorted_list 3rd arg tuple descriptor
# ("t"+element count+element descs; int/bool->i, float->f, str->s, big->b).
a: list[tuple[int, int]] = [(3, 1), (1, 2), (2, 0)]
print(sorted(a))
b: list[tuple[str, int]] = [("b", 1), ("a", 2)]
print(sorted(b))
c: list[tuple[float, float]] = [(2.5, 0.0), (1.5, 9.0)]
print(sorted(c))
