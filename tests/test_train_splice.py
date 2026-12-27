#!/usr/bin/env python3
"""tests/test_train_splice.py -- R75 selfhost_splice 增量缓存 / rename 快路径单测。

覆盖（全部离线，~1s）：
  * rename 缓存按「输入文本 + 可见名映射」命中/失效（可见名变化、文本变化）；
  * 坏 JSON（顶层是 []）与 text2 文件损坏 -> miss（不得抛异常/不得误用）；
  * rename 恒等变换快路径（无改名时 before==after 直接通过；文本变了必须失败）；
  * prep 缓存按「源文件内容 sha + 层内文件集合」命中；源文件变化即失效；
  * 写入 key 用 module_source 读取时的 snap（不重读盘），不会把新内容写进旧 key。
"""
import ast
import collections
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(ROOT, "tools")
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)
import selfhost_splice as S  # noqa: E402


class RenameCacheTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="splice-cache-test-")
        self.cache = S.RenameCache(self.tmp)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _ok_validation(self, text, vis):
        text2 = S.ModuleRenamer(text, vis).run(ast.parse(text))
        val = S.validate_rename(text, text2, vis, "unit")
        self.assertTrue(val["ast_ok"] and val["token_ok"], val)
        return text2, val

    def test_literal_dispatch(self):
        text = ("def f():\n    match key():\n        case 'a' | 'b' if ok():\n"
                "            return emit()\n        case _:\n            return 0\n")
        self.assertEqual(self._ok_validation(text, {})[0], text)
        names = {name: "prefix_" + name for name in ("key", "ok", "emit")}
        renamed, _ = self._ok_validation(text, names)
        for name in names.values():
            self.assertIn(name + "()", renamed)
        capture = text.replace("case _:", "case result:")
        self.assertEqual(self._ok_validation(capture, {})[0], capture)
        renamed_cap, _ = self._ok_validation(capture, names)
        for name in names.values():
            self.assertIn(name + "()", renamed_cap)
        self.assertIn("case result:", renamed_cap)

    def test_rename_roundtrip_and_key_invalidation(self):
        text = "def f():\n    return 1\n"
        vis = collections.OrderedDict([("f", "f")])
        text2, val = self._ok_validation(text, vis)
        self.cache.store(text, vis, text2, 0, val)
        got = self.cache.load(text, vis)
        self.assertIsNotNone(got)
        self.assertEqual(got["text2"], text2)
        # Visible-name mapping change -> miss
        vis2 = collections.OrderedDict([("f", "g")])
        self.assertIsNone(self.cache.load(text, vis2))
        # Input text change -> miss
        self.assertIsNone(self.cache.load(text + "\n", vis))

    def test_rename_bad_json_is_miss(self):
        text = "x = 1\n"
        vis = collections.OrderedDict([("x", "x")])
        self.cache.store(text, vis, text, 0,
                         dict(ast_ok=True, token_ok=True, renamed=0, detail=""))
        key = self.cache._key(text, vis)
        with open(os.path.join(self.cache.dir, key + ".json"), "w") as f:
            f.write("[]")
        self.assertIsNone(self.cache.load(text, vis))

    def test_rename_corrupt_text_is_miss(self):
        text = "y = 2\n"
        vis = collections.OrderedDict([("y", "y")])
        self.cache.store(text, vis, text, 0,
                         dict(ast_ok=True, token_ok=True, renamed=0, detail=""))
        key = self.cache._key(text, vis)
        with open(os.path.join(self.cache.dir, key + ".py"), "a") as f:
            f.write("# corrupt\n")
        self.assertIsNone(self.cache.load(text, vis))

    def test_identity_checks_nested_statements(self):
        text = "def f(x):\n    while x:\n        x = x - 1\n    return x\n"
        self.assertEqual(S.ModuleRenamer(text, {"f":"f"}).run(ast.parse(text)), text)
        wrappers = ["if x:\n    pass\nelse:\n", "try:\n    pass\nfinally:\n",
                    "try:\n    pass\nexcept Exception:\n", "def f(x):\n"]
        if hasattr(ast, "Match"):
            wrappers.append("match x:\n    case 1:\n")
            for w in wrappers[:-1]:
                ok = w + "    match x:\n        case 1: pass\n"
                self.assertEqual(S.ModuleRenamer(ok, {}).run(ast.parse(ok)), ok)
        reduced = S.ModuleRenamer._identity_stmts - {ast.Delete}
        with mock.patch.object(S.ModuleRenamer, "_identity_stmts", reduced):
            for w in wrappers:
                indent = "        " if w.startswith("match ") else "    "
                bad = w + indent + "del x\n"
                with self.assertRaisesRegex(S.SpliceError, "unsupported statement Delete"):
                    S.ModuleRenamer(bad, {}).run(ast.parse(bad))

    @unittest.skipUnless(hasattr(ast, "Match"), "requires Python 3.10+ match")
    def test_match_rename_and_capture_shadowing(self):
        src = (
            "class C:\n"
            "    __match_args__ = ('v',)\n"
            "    def __init__(self, v):\n"
            "        self.v = v\n"
            "class Box:\n"
            "    V = 7\n"
            "K = 42\n"
            "def pick():\n"
            "    return C(7)\n"
            "def f(local_x):\n"
            "    match pick():\n"
            "        case C(Box.V) if K == 42:\n"
            "            return K\n"
            "        case C(v=bound) as matched if bound == local_x:\n"
            "            return matched.v\n"
            "        case {Box.V: val, **rest}:\n"
            "            return val + len(rest)\n"
            "        case [*tail] if len(tail) > 0:\n"
            "            return len(tail)\n"
            "        case 1 | 2:\n"
            "            return K\n"
            "    return 0\n"
            "def shadow_k():\n"
            "    match [10]:\n"
            "        case [K]:\n"
            "            return K + pick().v\n"
            "    return 0\n"
        )
        vis = collections.OrderedDict([
            ("C", "ParserC"),
            ("Box", "ParserBox"),
            ("K", "K_parser"),
            ("pick", "pick_parser"),
            ("f", "f_parser"),
            ("shadow_k", "shadow_k_parser"),
        ])
        out = S.ModuleRenamer(src, vis).run(ast.parse(src))
        self.assertIn("case ParserC(ParserBox.V) if K_parser == 42:", out)
        self.assertIn("return K_parser", out)
        self.assertIn("case ParserC(v=bound) as matched if bound == local_x:", out)
        self.assertIn("case {ParserBox.V: val, **rest}:", out)
        self.assertIn("case [K]:", out)
        self.assertIn("return K + pick_parser().v", out)
        val = S.validate_rename(src, out, vis, "match-unit")
        self.assertTrue(val["ast_ok"] and val["token_ok"], val)
        ids = S.collect_identifiers(ast.parse(src))
        self.assertTrue({"bound", "matched", "rest", "tail", "v"} <= ids)
        bad = "match 1:\n    case K:\n        pass\n"
        with self.assertRaisesRegex(S.SpliceError, "global pattern binding not supported"):
            S.ModuleRenamer(bad, vis).run(ast.parse(bad))

    def test_overlapping_shadow_intervals(self):
        text = ("def one(): pass\ndef two(): pass\ndef middle(x=two): pass\n"
                "def one(): pass\ndef two(): pass\n")
        owners = ["unit"] * 8
        with self.assertRaisesRegex(S.SpliceError, "two is read at module load"):
            S.shadowed_bindings(ast.parse(text), owners, "example")
        safe = ast.parse(text.replace("middle(x=two): pass", "middle(): return two"))
        self.assertEqual(len(S.shadowed_bindings(safe, owners, "example")), 2)

    def test_identity_fast_path(self):
        text = "z = 3\n"
        vis = collections.OrderedDict([("z", "z")])
        self.assertTrue(S.validate_rename(text, text, vis, "unit")["ast_ok"])
        bad = S.validate_rename(text, text + "\n", vis, "unit")
        self.assertFalse(bad["ast_ok"])
        self.assertFalse(bad["token_ok"])

    def _fake_selfhost(self):
        fake = os.path.join(self.tmp, "selfhost")
        os.makedirs(fake, exist_ok=True)
        with open(os.path.join(fake, "a.py"), "w") as f:
            f.write("A = 1\n")
        return fake

    def test_prep_roundtrip_and_content_invalidation(self):
        fake = self._fake_selfhost()
        old = S.SELFHOST
        S.SELFHOST = fake
        try:
            meta = dict(file="a.py", tag="tok", desc="unit")
            layer_files = {"a.py"}
            snap = {}
            text, orig_lines, trim = S.module_source(meta, "drop", snap)
            self.assertEqual(snap["a.py"], S.sha256_text(text))
            tree = ast.parse(text)
            prep = dict(text=text, orig_lines=orig_lines, trim=trim,
                        stripped_imports=[],
                        imports=collections.OrderedDict(),
                        tops=S.collect_tops(tree),
                        identifiers=S.collect_identifiers(tree))
            self.cache.store_prep(meta, "drop", layer_files, prep, snap=snap)
            got = self.cache.load_prep(meta, "drop", layer_files)
            self.assertIsNotNone(got)
            self.assertEqual(got["text"], text)
            self.assertEqual(got["tops"]["A"]["kind"], "global")
            # Source file content change -> key change -> miss (must not reuse old prep)
            with open(os.path.join(fake, "a.py"), "a") as f:
                f.write("# changed\n")
            self.assertIsNone(self.cache.load_prep(meta, "drop", layer_files))
        finally:
            S.SELFHOST = old

    def test_prep_bad_json_is_miss(self):
        fake = self._fake_selfhost()
        old = S.SELFHOST
        S.SELFHOST = fake
        try:
            meta = dict(file="a.py", tag="tok", desc="unit")
            layer_files = {"a.py"}
            snap = {}
            text, _orig_lines, _trim = S.module_source(meta, "drop", snap)
            key = self.cache._key_from_snap(meta, "drop", layer_files, snap)
            self.cache.store_prep(meta, "drop", layer_files,
                                  dict(text=text, orig_lines=1, trim=None,
                                       stripped_imports=[],
                                       imports=collections.OrderedDict(),
                                       tops=collections.OrderedDict(),
                                       identifiers=set()), snap=snap)
            with open(os.path.join(self.cache.prep_dir, key + ".json"), "w") as f:
                f.write("[]")
            self.assertIsNone(self.cache.load_prep(meta, "drop", layer_files))
        finally:
            S.SELFHOST = old

    def test_store_prep_uses_captured_snap_not_reread(self):
        fake = self._fake_selfhost()
        old = S.SELFHOST
        S.SELFHOST = fake
        try:
            meta = dict(file="a.py", tag="tok", desc="unit")
            layer_files = {"a.py"}
            snap = {}
            text, orig_lines, trim = S.module_source(meta, "drop", snap)
            tree = ast.parse(text)
            os.remove(os.path.join(fake, "a.py"))  # Simulate source file disappearing/changing during build
            self.cache.store_prep(
                meta, "drop", layer_files,
                dict(text=text, orig_lines=orig_lines, trim=trim,
                     stripped_imports=[], imports=collections.OrderedDict(),
                     tops=S.collect_tops(tree),
                     identifiers=S.collect_identifiers(tree)), snap=snap)
            key = self.cache._key_from_snap(meta, "drop", layer_files, snap)
            # Persisted key comes from the first-read snap (does not re-read disk), but load cannot find the file afterwards -> miss
            self.assertTrue(os.path.exists(os.path.join(self.cache.prep_dir, key + ".py")))
            self.assertIsNone(self.cache.load_prep(meta, "drop", layer_files))
        finally:
            S.SELFHOST = old


if __name__ == "__main__":
    unittest.main(verbosity=2)
