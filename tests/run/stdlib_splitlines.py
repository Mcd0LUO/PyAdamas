# Consumers of splitlines must agree on the line boundaries they share.
import argparse
import pprint
import shutil
import string
import tempfile
import textwrap


text = "一\u2028\u2029\x85二\x1c\x1d\x1e三\r\n四"
print(textwrap.indent(text, "> ").encode().hex())
print(textwrap.indent(text, "!", lambda line: len(line) == 1).encode().hex())
print(textwrap.indent(" \u2028\t\x85\u3000\u2029x", "!").encode().hex())
for end in ["\r\n", "\x1c", "\x85", "\u2028", "\u2029"]:
    try:
        string.Template("x" + end + "中 $").substitute({})
    except ValueError as e:
        print(str(e))


directory = tempfile.mkdtemp()
try:
    filename = directory + "/lines.args"
    h = open(filename, "w")
    h.write("--name\u2028alice\x85alpha\vbeta\x1cgamma\u2029")
    h.close()
    parser = argparse.ArgumentParser(prog="lines", fromfile_prefix_chars="@")
    parser.add_argument("--name")
    parser.add_argument("items", nargs="*")
    args = parser.parse_args(["@" + filename])
    print(args.name, args.items)
finally:
    shutil.rmtree(directory, ignore_errors=True)

print(pprint.pformat("alpha\u2028beta\x85gamma\u2029delta", width=16))

# --- expect ---
# 3e20e4b880e280a8e280a9c2853e20e4ba8c1c1d1e3e20e4b8890d0a3e20e59b9b
# e4b880e280a821e280a921c285e4ba8c1c211d211ee4b8890d0a21e59b9b
# 20e280a809c285e38080e280a92178
# Invalid placeholder in string: line 2, col 3
# Invalid placeholder in string: line 2, col 3
# Invalid placeholder in string: line 2, col 3
# Invalid placeholder in string: line 2, col 3
# Invalid placeholder in string: line 2, col 3
# alice ['alpha', 'beta', 'gamma']
# ('alpha\u2028'
#  'beta\x85'
#  'gamma\u2029'
#  'delta')
