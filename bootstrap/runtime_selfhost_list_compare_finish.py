def main() -> None:
    xs: list[str] = ["alpha", "beta", "gamma"]
    k = "be" + "ta"
    print(int(k in xs), int("delta" in xs))


main()
