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

    def test_rename_roundtrip_and_key_invalidation(self):
        text = "def f():\n    return 1\n"
        vis = collections.OrderedDict([("f", "f")])
        text2, val = self._ok_validation(text, vis)
        self.cache.store(text, vis, text2, 0, val)
        got = self.cache.load(text, vis)
        self.assertIsNotNone(got)
        self.assertEqual(got["text2"], text2)
        # 可见名映射变化 -> miss
        vis2 = collections.OrderedDict([("f", "g")])
        self.assertIsNone(self.cache.load(text, vis2))
        # 输入文本变化 -> miss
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
        if hasattr(ast, "Match"):
            for wrapper in ("if x:\n    pass\nelse:\n", "try:\n    pass\nfinally:\n",
                            "try:\n    pass\nexcept Exception:\n", "def f(x):\n"):
                bad = wrapper + "    match x:\n        case 1: pass\n"
                with self.assertRaisesRegex(S.SpliceError, "unsupported statement Match"):
                    S.ModuleRenamer(bad, {}).run(ast.parse(bad))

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
            # 源文件内容变化 -> key 变化 -> miss（不得复用旧 prep）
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
            os.remove(os.path.join(fake, "a.py"))  # 模拟构建中源文件消失/变更
            self.cache.store_prep(
                meta, "drop", layer_files,
                dict(text=text, orig_lines=orig_lines, trim=trim,
                     stripped_imports=[], imports=collections.OrderedDict(),
                     tops=S.collect_tops(tree),
                     identifiers=S.collect_identifiers(tree)), snap=snap)
            key = self.cache._key_from_snap(meta, "drop", layer_files, snap)
            # 落盘 key 来自首次读取的 snap（不重读盘），但此后 load 取不到文件 -> miss
            self.assertTrue(os.path.exists(os.path.join(self.cache.prep_dir, key + ".py")))
            self.assertIsNone(self.cache.load_prep(meta, "drop", layer_files))
        finally:
            S.SELFHOST = old


if __name__ == "__main__":
    unittest.main(verbosity=2)
