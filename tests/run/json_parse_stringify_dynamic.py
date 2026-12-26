# json_parse_stringify_dynamic.py -- dynamic JSON: json.parse / json.stringify + access helpers
#
# LSP scenario: message shapes are determined by the peer; a static sample is unavailable. json.parse(text) returns
# unknown; at runtime it is dict[str,unknown] / list[unknown] / scalar; null/bool use
# boxed values with no outgoing edges, so parse->stringify round trips keep true/false/null (unlike
# the static json.loads(sample) path, no sample is needed here).
import json

# -- Round trip: scalar / container / nested (matching CPython json.dumps(json.loads(text))) --
print(json.stringify(json.parse('{"a": 1, "b": 2.5, "c": true, "d": false, "e": null, "f": "s"}')))
print(json.stringify(json.parse("[1, [2, [3, {}]], []]")))
print(json.stringify(json.parse('{"x": {"y": [1, {"z": null}]}}')))
print(json.stringify(json.parse("null")), json.stringify(json.parse("true")),
      json.stringify(json.parse("false")))
print(json.stringify(json.parse("0")), json.stringify(json.parse("-9223372036854775808")))
print(json.stringify(json.parse("1e3")), json.stringify(json.parse("-0.0")),
      json.stringify(json.parse("1.5")))
print(json.stringify(json.parse('"a\\tb\\nc"')), json.stringify(json.parse('"\\u4e2d\\u6587"')))
print(json.stringify(json.parse('"\\ud83d\\ude00"')), json.stringify(json.parse('"héllo"')))

# When the static type is known and homogeneous, stringify uses the descriptor path (bool/float exact)
print(json.stringify({"ok": True, "flag": False}))
print(json.stringify({"xs": [1.5, 2.0]}))
print(json.stringify([True, False]))
print(json.stringify(None), json.stringify(True), json.stringify(2.5))
# Heterogeneous container (dict[str,unknown]) unknown positions match CPython: None/bool
# encode as JSON null/true/false respectively, no longer confused with 0/1.
print(json.stringify({"a": 1, "b": [True, None]}))
print(json.stringify({"a": 1, "b": [json.bool(True), json.null()]}))

# -- Dynamic access (typical LSP usage) --
text = '{"jsonrpc": "2.0", "id": 7, "method": "initialize", "params": {"rootUri": "file:///w", "capabilities": {"hover": true, "n": 3}}}'
msg = json.parse(text)
d = json.as_dict(msg)
print(d["jsonrpc"], d["id"], json.as_str(d["method"]))
print(json.as_str(json.path(msg, ["params", "rootUri"])))
print(json.as_int(json.path(msg, ["params", "capabilities", "n"])),
      json.as_bool(json.path(msg, ["params", "capabilities", "hover"])))
print(json.type(msg), json.type(d["id"]), json.type(d["method"]), json.type(d["params"]))
print(json.len(msg), json.keys(msg))
print(json.has(d, "method"), json.has(d, "nope"))
print(json.is_null(json.get_or(d, "nope", json.null())),
      json.is_null(json.get_or(d, "method", json.null())))
print(json.get_or(d, "nope", 42))

# Arrays: as_list + indexing / len / iteration
arr = json.as_list(json.parse('[10, "x", true, null]'))
print(len(arr), arr[0], json.as_str(arr[1]), json.as_bool(arr[2]), json.is_null(arr[3]))
total = 0
for e in json.as_list(json.parse("[1, 2, 3]")):
    total += json.as_int(e)
print("sum", total)

# -- Building JSON-RPC replies: use json.bool/json.null for bool/null in unknown positions --
resp = {"jsonrpc": "2.0", "id": json.get(d, "id"),
        "result": {"ok": json.bool(True), "err": json.bool(False), "extra": json.null()}}
print(json.stringify(resp))

# -- from-import aliases (same lower_json path) --
from json import parse, stringify
print(stringify(parse('{"k": [1, null]}')))

# -- End to end: read LSP frame from binary pipe -> json.parse -> build reply --
import subprocess
import sys

_py = sys.executable if sys.argv[0].endswith(".py") else ("python" if sys.platform == "win32" else "python3")
_code = "import sys; sys.stdout.buffer.write(b'Content-Length: 51\\r\\n\\r\\n{\"jsonrpc\": \"2.0\", \"id\": 1, \"method\": \"initialize\"}')"
p = subprocess.Popen([_py, "-c", _code], stdout=subprocess.PIPE)
f = p.stdout
header = f.readline()
blank = f.readline()          # header ends with a blank line (CRLF before the frame body)
n = int(header.split(":")[1].strip())
raw = f.read(n)
p.wait()
req = json.parse(raw)
print("lsp:", len(blank) == 2, json.len(req), json.as_str(json.get(req, "method")))
reply = {"jsonrpc": "2.0", "id": json.get(req, "id"),
         "result": {"capabilities": {"hoverProvider": json.bool(True)}}}
print(json.stringify(reply))

# -- Error input: catchable exceptions --
try:
    json.parse("{bad")
except ValueError as e:
    print("ValueError:", str(e))
for bad in ['[1,]', '{"a":}', 'nul', '1 2', '', '{"a" 1}']:
    try:
        json.parse(bad)
        print("no error")
    except ValueError:
        print("ValueError")
try:
    json.parse("9223372036854775808")
except ValueError as e:
    print("overflow:", str(e))
try:
    json.parse("[" * 600 + "]" * 600)
except ValueError as e:
    print("depth:", str(e))
try:
    json.as_str(d["id"])
except TypeError:
    print("as_str TypeError")
try:
    json.get(d, "missing")
except KeyError:
    print("KeyError")

# --- expect ---
# {"a": 1, "b": 2.5, "c": true, "d": false, "e": null, "f": "s"}
# [1, [2, [3, {}]], []]
# {"x": {"y": [1, {"z": null}]}}
# null true false
# 0 -9223372036854775808
# 1000.0 -0.0 1.5
# "a\tb\nc" "\u4e2d\u6587"
# "\ud83d\ude00" "h\u00e9llo"
# {"ok": true, "flag": false}
# {"xs": [1.5, 2.0]}
# [true, false]
# null true 2.5
# {"a": 1, "b": [true, null]}
# {"a": 1, "b": [true, null]}
# 2.0 7 initialize
# file:///w
# 3 True
# dict int str dict
# 4 ['jsonrpc', 'id', 'method', 'params']
# True False
# True False
# 42
# 4 10 x True True
# sum 6
# {"jsonrpc": "2.0", "id": 7, "result": {"ok": true, "err": false, "extra": null}}
# {"k": [1, null]}
# lsp: True 3 initialize
# {"jsonrpc": "2.0", "id": 1, "result": {"capabilities": {"hoverProvider": true}}}
# ValueError: Expecting property name enclosed in double quotes: line 1 column 2 (char 1)
# ValueError
# ValueError
# ValueError
# ValueError
# ValueError
# ValueError
# overflow: json: integer out of int64 range at offset 0
# depth: maximum nesting depth exceeded (512)
# as_str TypeError
# KeyError
