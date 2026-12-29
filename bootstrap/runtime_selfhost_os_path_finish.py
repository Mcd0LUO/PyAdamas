import os


def main() -> None:
    print(os.path.join("a", "b"), os.path.join("a/", "b"), os.path.join("a", "/b"))
    print(os.path.join("", "a"), os.path.join("a", ""), os.path.join("a", "b", "c"))
    print(os.path.join("/a", "b", "c"), os.path.join("a", "", "b"))
    print(os.path.join("a", "b/"), os.path.join("a", "b/", ""))
    print(os.path.relpath("a/b", "a"), os.path.relpath("a/b/c", "a"))
    print(os.path.relpath("/a/b", "/a"), os.path.relpath("/a/b", "/a/c"))
    print(os.path.relpath("a", "a"), os.path.relpath("a/b", "a/b"))
    print(os.path.relpath("/x/y/z", "/x"), os.path.relpath("x", "."))
    print(os.path.abspath("."), os.path.abspath("a/b"))
    print(os.path.abspath("/a/../b"))
    print(os.path.expanduser("~"), os.path.expanduser("~/x"))
    print(os.path.expanduser("plain"), os.path.expanduser("~__pa_no_such_user__/x"))
    print(os.path.realpath("."), os.path.realpath("tests"))
    try:
        os.path.relpath("")
    except ValueError as e:
        print("rel_err", str(e))


main()
