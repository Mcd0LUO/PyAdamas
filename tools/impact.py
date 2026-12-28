"""PYA-native reverse caller index for the compiler fragments in the current tree."""
import subprocess
import os
import sys


def calls(line: str) -> list[str]:
    result: list[str] = []
    i: int = 0
    while i < len(line):
        c: str = line[i]
        if c == "#":
            break
        if c == chr(34) or c == chr(39):
            i += 1
            while i < len(line) and line[i] != c:
                if line[i] == chr(92):
                    i += 1
                i += 1
        elif c == "_" or c.isalpha():
            start: int = i
            i += 1
            while i < len(line) and (line[i] == "_" or line[i].isalnum()):
                i += 1
            if i < len(line) and line[i] == "(" and (start == 0 or line[start-1] != "."):
                result.append(line[start:i])
            continue
        i += 1
    return result


def sources() -> list[str]:
    result = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard", "--", "src"], capture_output=True, text=True)
    if result.returncode != 0:
        raise ValueError(result.stderr[:200])
    paths: list[str] = []
    for name in result.stdout.split(chr(10)):
        if name.endswith(".py") and os.path.isfile(name):
            paths.append(name)
    return paths


class Index:
    def __init__(self):
        self.location: dict[str, str] = {}
        self.files: dict[str, str] = {}
        self.reverse: dict[str, list[str]] = {}
        self.counts: dict[str, int] = {}
        self.duplicates: set[str] = set()

    def add(self, path: str) -> None:
        handle = open(path, "r")
        text: str = handle.read()
        handle.close()
        owner: str = ""
        for number, line in enumerate(text.split(chr(10))):
            if line.startswith("def "):
                owner = line[4:].split("(")[0].strip()
                if owner in self.location:
                    self.duplicates.add(owner)
                self.location[owner] = path + ":" + str(number + 1)
                self.files[owner] = path
                continue
            if line and not line[0].isspace() and not line.startswith("#"):
                owner = ""
            if not owner or "(" not in line:
                continue
            for target in calls(line):
                self.counts[target] = self.counts.get(target, 0) + 1
                if target not in self.reverse:
                    empty: list[str] = []
                    self.reverse[target] = empty
                parents: list[str] = self.reverse[target]
                if owner not in parents:
                    parents.append(owner)

    def impact(self, key: str) -> int:
        queue: list[str] = []
        seen: set[str] = set()
        for name in self.location:
            if name == key or self.files[name] == key:
                if name in self.duplicates:
                    print("ambiguous:", name)
                    return 2
                queue.append(name)
                seen.add(name)
        if not queue:
            print("no top-level definition:", key)
            return 2
        cursor: int = 0
        touched: set[str] = set()
        while cursor < len(queue):
            target: str = queue[cursor]
            cursor += 1
            touched.add(self.files[target])
            if target not in self.reverse:
                continue
            for parent in self.reverse[target]:
                if parent not in seen and parent not in self.duplicates:
                    print(self.location[parent], parent, "->", target)
                    seen.add(parent)
                    queue.append(parent)
        print("affected functions:", len(seen), "fragments:", len(touched))
        return 0

    def state(self, paths: list[str]) -> int:
        containers: set[str] = set()
        statements: int = 0
        for path in paths:
            handle = open(path, "r")
            text: str = handle.read()
            handle.close()
            for num, raw in enumerate(text.split(chr(10))):
                if ": " in raw and raw == raw.strip() and " = " in raw:
                    hint: str = raw.split(": ")[1]
                    if hint.startswith("list[") or hint.startswith("dict[") or hint.startswith("set["):
                        containers.add(raw.split(":")[0])
                if raw.strip().startswith("global "):
                    print(path + ":" + str(num + 1), raw.strip())
                    statements += 1
        print("module containers:", len(containers), "global statements:", statements)
        return 0


    def hotspots(self) -> int:
        ranks: list[str] = []
        for name in self.counts:
            if name not in self.location or name in self.duplicates:
                continue
            if "type" not in name and "_ty" not in name and not name.startswith("ty_"):
                continue
            pos: int = 0
            while pos < len(ranks) and self.counts[ranks[pos]] >= self.counts[name]:
                pos += 1
            ranks.insert(pos, name)
        print("static call sites / distinct callers / definition")
        for key in ranks[:20]:
            print(self.counts[key], len(self.reverse[key]), self.location[key], key)
        return 0


def changed_symbols(diff: str) -> list[str]:
    # Zero-context hunk headings name enclosing functions; also catch new definitions.
    names: list[str] = []
    for line in diff.split(chr(10)):
        heading: str = ""
        if line.startswith("@@ ") and " @@ " in line:
            heading = line.split(" @@ ")[1].strip()
        elif line.startswith("+def ") or line.startswith("-def "):
            heading = line[1:]
        elif line.startswith("+") and len(line) > 1 and line[1].isalpha():
            heading = line[1:]
        if "(" in heading:
            words: list[str] = heading.split("(")[0].split()
            if words:
                name: str = words[-1].strip("*")
                if name and name not in names:
                    names.append(name)
    return names


def signals(paths: list[str]) -> int:
    idx = Index()
    indexed: bool = False
    for path in paths:
        diff = subprocess.run(["git", "diff", "--no-renames", "-U0", "HEAD", "--", path], capture_output=True, text=True)
        if diff.returncode != 0:
            return 2
        names: list[str] = changed_symbols(diff.stdout)
        if not diff.stdout and os.path.isfile(path):
            # New untracked files have no HEAD diff.
            handle = open(path, "r")
            names = changed_symbols("+" + handle.read().replace(chr(10), chr(10) + "+"))
            handle.close()
        if names and path.startswith("src/") and not indexed:
            for source in sources():
                idx.add(source)
            indexed = True
        for name in names:
            print("symbol", name)
            if path.startswith("src/") and name in idx.reverse and name not in idx.duplicates:
                for parent in idx.reverse[name]:
                    if parent not in idx.duplicates:
                        print("caller", parent, idx.files[parent])
    return 0


def main() -> int:
    if len(sys.argv) > 2 and sys.argv[1] == "--signals":
        return signals(sys.argv[2:])
    if len(sys.argv) != 2:
        print("usage: impact.py SYMBOL | src/path.py | --types | --state | --signals PATH...")
        return 2
    idx = Index()
    paths: list[str] = sources()
    if sys.argv[1] == "--state":
        return idx.state(paths)
    for path in paths:
        idx.add(path)
    if sys.argv[1] == "--types":
        return idx.hotspots()
    return idx.impact(sys.argv[1])


if __name__ == "__main__":
    sys.exit(main())
