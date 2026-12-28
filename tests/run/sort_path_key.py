from pathlib import Path


def as_path(name: str) -> Path:
    return Path(name)


names = ["z", "a", "m"]
print(sorted(names, key=as_path))
names.sort(key=as_path, reverse=True)
print(names)
paths = [Path("z"), Path("a")]
for path in sorted(paths, key=lambda x: x):
    print(str(path))


def folded(name: str) -> object:
    return Path(name.lower())


labels = ["Z", "a", "A", "z", "b"]
print(sorted(labels, key=folded))
labels.sort(key=folded, reverse=True)
print(labels)
components = [Path("a.b"), Path("a/z"), Path("b"), Path("a")]
components.sort()
print([str(p) for p in components])
print([str(p) for p in sorted(components, reverse=True)])

# --- expect ---
# ['a', 'm', 'z']
# ['z', 'm', 'a']
# a
# z
# ['a', 'A', 'b', 'Z', 'z']
# ['Z', 'z', 'b', 'a', 'A']
# ['a', 'a/z', 'a.b', 'b']
# ['b', 'a.b', 'a/z', 'a']
