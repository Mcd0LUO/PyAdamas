import re


def main() -> None:
    print(re.escape("a.b*c? (d) [e]+ \\f ^$ #&~ \t\n"))
    print(re.escape("plain_word_123"))
    m = re.search(r"(?P<word>\w+)-(?P<num>\d+)", "caf\u00e9 abc-42!")
    if m is not None:
        print(m.group(0), m.group(1), m.group(2))
        print(m.group("word"), m.group("num"))
        print(m.start(0), m.end(0), m.span(1))
        print(m.lastindex, m.lastgroup)
        gs = m.groups()
        print(gs[0], gs[1], len(gs))
        gd = m.groupdict()
        print(gd["word"], gd["num"])


main()
