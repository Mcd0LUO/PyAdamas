def main() -> None:
    d: dict[str, int] = {"alpha": 1, "long_key_name_1": 2, "long_key_name_2": 3}
    d["alpha"] = 10
    d["long_key_name_1"] = d.get("long_key_name_1", 0) + 5
    d["new_long_key_name"] = d.get("new_long_key_name", 0) + 7
    print("alpha" in d, "missing_key_name" in d)
    print(d["alpha"], d["long_key_name_1"], d.get("missing", -1))
    print(list(d.keys()))
    print(list(d.values()))

    s1: set[int] = {1, 2, 3, 100, -5}
    s2: set[int] = {1, 2, 3, 100, -5}
    s3: set[int] = {1, 2, 3}
    print(s1 == s2, s1 == s3)
    print(s3 <= s1, s3 < s1, s1 >= s3, s1 > s3, s1 < s2)

    t1: set[str] = {"short", "very_long_string_key_a", "very_long_string_key_b"}
    t2: set[str] = {"short", "very_long_string_key_a", "very_long_string_key_b"}
    t3: set[str] = {"short", "very_long_string_key_a"}
    print(t1 == t2, t1 == t3)
    print(t3 <= t1, t3 < t1, t1 >= t3, t1 > t3)

    hf: dict[float, int] = {0.0: 1, 1.0: 2, 3.5: 3}
    print(hf[-0.0], hf[1.0], hf[3.5])
    print(hash(0.0) == hash(-0.0), hash(1.0) == hash(1))


main()
