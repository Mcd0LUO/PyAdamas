from pathlib import Path


def main() -> None:
    p = Path("/a//b/./c/file.tar.gz")
    print(str(p), p.name, p.stem, p.suffix, int(p.is_absolute()))
    print(str(p.parent), p.parts)
    q = p.with_name("other.txt").with_suffix(".md")
    print(str(q), str(p.relative_to("/a/b")))
    j = Path("/a") / "b/c"
    print(str(j), int(j == Path("/a/b/c")), int(j < p))
    print(len(p.parents), str(p.parents[0]), str(p.parents[-1]))
    ps: list[Path] = [Path("/b/a"), Path("/a/z"), Path("/a/b")]
    ps.sort()
    print(str(ps[0]), str(ps[1]), str(ps[2]))


main()
