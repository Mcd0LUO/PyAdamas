"""PYA-native source inventory, review trends and direct-call candidates."""
import subprocess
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


def git(args: list[str]) -> str:
    result = subprocess.run(["git"] + args, capture_output=True, text=True)
    if result.returncode != 0:
        raise ValueError(result.stderr[:300])
    return result.stdout


def symbol(line: str) -> str:
    if line.startswith("def ") and "(" in line:
        return line[4:].split("(")[0].strip()
    return ""


def duplicates(paths: list[str], sources: list[str]) -> int:
    # Compare bodies exactly, ignoring blank lines, full-line comments and the signature.
    first: dict[str, str] = {}
    repeats: int = 0
    for index, text in enumerate(sources):
        location: str = ""
        body: list[str] = []
        for number, line in enumerate(text.split(chr(10)) + ["<end>"]):
            if not line.strip() or line.strip().startswith("#"):
                continue
            if not line[0].isspace():
                if location and len(body) >= 5:
                    key: str = chr(10).join(body)
                    if key in first:
                        print("- `" + first[key] + "` / `" + location + "` (" + str(len(body)) + " lines)")
                        repeats += 1
                    else:
                        first[key] = location
                body.clear()
                location = ""
                if line.startswith("def ") and line.rstrip().endswith(":"):
                    location = paths[index] + ":" + str(number + 1) + " " + symbol(line)
            elif location:
                body.append(line.rstrip())
    return repeats


def report(revision: str, graph: bool) -> list[int]:
    files: list[str] = []
    paths: list[str] = []
    groups: list[str] = []
    owners: dict[str, str] = {}
    sources: list[str] = []
    counts: dict[str, int] = {}
    sizes: dict[str, int] = {}
    loops: dict[str, int] = {}
    edges: dict[str, int] = {}
    total: int = 0
    definitions: int = 0
    cursors: int = 0
    for path in git(["ls-tree", "-r", "--name-only", revision, "--", "src"]).split(chr(10)):
        if not path.endswith(".py"):
            continue
        group: str = path.split("/")[1]
        if group not in groups:
            groups.append(group)
        files.append(group)
        paths.append(path)
        text: str = git(["show", revision + ":" + path])
        sources.append(text)
        for line in text.split(chr(10)):
            stripped: str = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            total += 1
            sizes[group] = sizes.get(group, 0) + 1
            if stripped.startswith("while "):
                loops[group] = loops.get(group, 0) + 1
                cursors += 1
            key: str = symbol(line)
            if key:
                definitions += 1
                counts[group] = counts.get(group, 0) + 1
                if key in owners:
                    owners[key] = ""
                else:
                    owners[key] = group
    if not files:
        raise ValueError("no compiler sources in revision")
    if graph:
        for index, body in enumerate(sources):
            caller: str = files[index]
            for raw in body.split(chr(10)):
                if raw.strip().startswith("def "):
                    continue
                for callee in calls(raw):
                    target: str = owners.get(callee, "")
                    if target and target != caller:
                        edge: str = caller + " " + target
                        edges[edge] = edges.get(edge, 0) + 1
        print("| Module | Lines | Top-level functions | while |")
        print("|---|---:|---:|---:|")
        for module in groups:
            print("|", module, "|", sizes.get(module, 0), "|", counts.get(module, 0), "|", loops.get(module, 0), "|")
        print()
        print("```mermaid")
        print("flowchart LR")
        for name in groups:
            print("    m_" + name + "[" + name + "]")
        for origin in groups:
            for dest in groups:
                hits: int = edges.get(origin + " " + dest, 0)
                if hits:
                    print("    m_" + origin + " -->|" + str(hits) + "| m_" + dest)
        print("```")
        print()
        print("## Duplicate body candidates")
        print()
        matches: int = duplicates(paths, sources)
        print()
        print("Repeated bodies (5+ lines):", matches)
    return [len(files), total, definitions, cursors]


def main() -> int:
    if len(sys.argv) > 2:
        print("usage: architecture.py [BASE]")
        return 2
    current: str = git(["rev-parse", "HEAD"]).strip()
    print("# Compiler source review " + current[:12])
    print()
    print("Tracked src/**/*.py at HEAD. Lines exclude blanks and full-line comments. Edges are lexical direct calls to unique top-level names; not runtime dependencies.")
    print()
    now: list[int] = report(current, True)
    if len(sys.argv) == 2:
        base: str = git(["rev-parse", "--verify", "--end-of-options", sys.argv[1] + "^{commit}"]).strip()
        old: list[int] = report(base, False)
        print()
        print("| Metric | " + base[:12] + " | " + current[:12] + " | Delta |")
        print("|---|---:|---:|---:|")
        labels: list[str] = ["Fragments", "Lines", "Top-level functions", "while"]
        for pos, label in enumerate(labels):
            print("|", label, "|", old[pos], "|", now[pos], "|", now[pos] - old[pos], "|")
    return 0


sys.exit(main())
