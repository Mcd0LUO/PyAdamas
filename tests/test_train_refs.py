#!/usr/bin/env python3
"""tests/test_train_refs.py —— tools/selfhost_refs.py 参考包与直接 CLI 预生成的单元测试。

覆盖：
  * 缓存键的六个维度（来源/路径/stage0/env/契约/opt+产物集合）与命中；
  * 按 case 加锁（并发只构建一次）、原子落盘、meta/blob 损坏自愈；
  * imports 等不确定输入保守不缓存；stage0 失败不落半成品；
  * 契约 env 与直接 CLI 的 shell env 继承两种语义；
  * 直接 CLI 预生成的 <basename>.ir/.asm 命名与内容、--names stem、以及
    tools/selfhost_switch_verify.py 的同名预生成入口；
  * 真实 build/lead/pyadamas 小样本（存在时）与 CLI 输出逐字节对拍。

运行：python3 tests/test_train_refs.py -v
"""

import glob
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
TOOLS = os.path.join(ROOT, "tools")
sys.path.insert(0, TOOLS)

import selfhost_refs as refs  # noqa: E402
import selfhost_switch_verify as verify  # noqa: E402

BASE_ENV = {k: os.environ[k] for k in ("PATH", "HOME", "TMPDIR", "LANG", "LC_ALL")
            if k in os.environ}

FAKE_STAGE0_SRC = """#!/usr/bin/env python3
import os, sys

mode, opt, case = sys.argv[1], sys.argv[2], sys.argv[3]
base = os.path.basename(case)
log = os.environ.get("FAKE_STAGE0_LOG")
if log:
    with open(log, "a", encoding="utf-8") as f:
        print("%s %s %s" % (mode, opt, base), file=f)
if mode == "asm" and base.startswith("asmerr"):
    sys.stderr.write("fake asm failure")
    sys.exit(3)
if mode == "ir" and base.startswith("irerr"):
    sys.stderr.write("fake ir failure")
    sys.exit(4)
line = "|".join([
    "MODE=" + mode,
    "OPT=" + opt,
    "CASE=" + case,
    "MARK=" + os.environ.get("FAKE_STAGE0_MARK", ""),
    "NO_RA=" + os.environ.get("PYADAMAS_NO_RA", ""),
    "CANON_IR_TEXT=" + os.environ.get("CANON_IR_TEXT", ""),
    "STDLIB=" + os.environ.get("PYADAMAS_STDLIB", ""),
    "FWD_TEMP=" + os.environ.get("PYADAMAS_FWD_TEMP", ""),
])
if mode == "asm":
    print("    .section .text")
    print("    .globl pa_main")
    print("pa_main:")
    print("    ret")
    print("# " + line)
else:
    print("; " + line)
"""

SEED_SHIM_SRC = """#!/usr/bin/env python3
import os, subprocess, sys

args = sys.argv[1:]
if not args or args[0] != "canonical":
    sys.stderr.write("shim: expected canonical")
    sys.exit(9)
case, out = args[1], args[2]
opt = "2" if "--opt-level=2" in args else "0"
stage0 = os.environ["FAKE_STAGE0"]
# Windows 不能直接执行 .py 脚本，需要经解释器启动（与 tools/selfhost_refs.py 一致）。
cmd0 = [sys.executable, stage0] if os.name == "nt" and stage0.endswith(".py") else [stage0]
for mode, path in (("asm", out), ("ir", out + ".ir")):
    p = subprocess.run(cmd0 + [mode, "-O" + opt, case], env=os.environ,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if p.returncode != 0:
        sys.stderr.write(p.stderr.decode("utf-8", "replace"))
        sys.exit(p.returncode)
    with open(path, "wb") as f:
        f.write(p.stdout)
"""


def _write(path, text, mode=0o644):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    os.chmod(path, mode)
    return path


def _read(path):
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


def _read_bytes(path):
    with open(path, "rb") as f:
        return f.read()


class _Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="refs-test-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.stage0 = _write(os.path.join(self.tmp, "fake_stage0.py"),
                             FAKE_STAGE0_SRC, 0o755)
        self.cache = os.path.join(self.tmp, "cache")
        self.log = os.path.join(self.tmp, "calls.log")

    def env(self, **kw):
        e = dict(BASE_ENV)
        e.update({"FAKE_STAGE0_LOG": self.log, "FAKE_STAGE0_MARK": "m"})
        e.update(kw)
        return e

    def pack(self, **kw):
        kw.setdefault("env", self.env())
        kw.setdefault("env_mode", "inherit")
        return refs.RefPack(self.stage0, self.cache, **kw)

    def calls(self):
        if not os.path.exists(self.log):
            return 0
        with open(self.log, "r", encoding="utf-8") as f:
            return len(f.readlines())

    def case(self, name, src):
        return _write(os.path.join(self.tmp, "cases", name), src)

    def metas(self):
        return glob.glob(os.path.join(self.cache, "refs", "*", "*", "meta.json"))


class KeyTests(_Base):
    def test_cache_hit_avoids_rebuild(self):
        case = self.case("a.py", "x = 1" + chr(10))
        p = self.pack()
        e1 = p.get(case, 0, want_ir=True)
        self.assertEqual(self.calls(), 2)
        e2 = p.get(case, 0, want_ir=True)
        self.assertEqual(self.calls(), 2)
        self.assertTrue(e2.hit)
        self.assertEqual(e1.asm, e2.asm)
        self.assertEqual(e1.ir, e2.ir)
        st = p.snapshot()
        self.assertEqual((st["hit"], st["built"]), (1, 1))

    def test_source_change_invalidates(self):
        case = self.case("a.py", "x = 1" + chr(10))
        p = self.pack()
        k1, _, _, _, _ = p.key_for(case, 0, True)
        p.get(case, 0, True)
        _write(case, "x = 2" + chr(10))
        k2, _, _, _, _ = p.key_for(case, 0, True)
        self.assertNotEqual(k1, k2)
        p.get(case, 0, True)
        self.assertEqual(self.calls(), 4)

    def test_path_is_part_of_key(self):
        a = self.case("a.py", "x = 1" + chr(10))
        b = self.case("b.py", "x = 1" + chr(10))
        p = self.pack()
        self.assertNotEqual(p.key_for(a, 0, True)[0], p.key_for(b, 0, True)[0])
        self.assertIsNone(p.lookup(b, 0, True))
        p.get(a, 0, True)
        p.get(b, 0, True)
        self.assertEqual(self.calls(), 4)

    def test_env_change_invalidates(self):
        case = self.case("a.py", "x = 1" + chr(10))
        p1 = self.pack(env=self.env(PYADAMAS_NO_RA="0"))
        p2 = self.pack(env=self.env(PYADAMAS_NO_RA="1"))
        e1 = p1.get(case, 0, True)
        e2 = p2.get(case, 0, True)
        self.assertNotEqual(e1.key, e2.key)
        self.assertEqual(self.calls(), 4)
        self.assertIn("NO_RA=0", e1.asm.decode("utf-8", "replace"))
        self.assertIn("NO_RA=1", e2.asm.decode("utf-8", "replace"))
        p1.get(case, 0, True)
        self.assertEqual(self.calls(), 4)

    def test_stage0_change_invalidates(self):
        case = self.case("a.py", "x = 1" + chr(10))
        p1 = self.pack()
        k1, _, _, _, _ = p1.key_for(case, 0, True)
        p1.get(case, 0, True)
        stage0b = _write(os.path.join(self.tmp, "fake_stage0_b.py"),
                         FAKE_STAGE0_SRC + "# variant" + chr(10), 0o755)
        p2 = refs.RefPack(stage0b, self.cache, env=self.env(), env_mode="inherit")
        k2, _, _, _, _ = p2.key_for(case, 0, True)
        self.assertNotEqual(k1, k2)
        p2.get(case, 0, True)
        self.assertEqual(self.calls(), 4)

    def test_opt_and_artifacts_are_distinct_keys(self):
        case = self.case("a.py", "x = 1" + chr(10))
        p = self.pack()
        k0 = p.key_for(case, 0, True)[0]
        k0_asm = p.key_for(case, 0, False)[0]
        k2 = p.key_for(case, 2, False)[0]
        self.assertEqual(len({k0, k0_asm, k2}), 3)

    def test_entry_meta_is_self_describing(self):
        case = self.case("a.py", "x = 1" + chr(10))
        p = self.pack()
        e = p.get(case, 0, True)
        metas = self.metas()
        self.assertEqual(len(metas), 1)
        with open(metas[0], "r", encoding="utf-8") as f:
            meta = json.load(f)
        d = os.path.dirname(metas[0])
        self.assertEqual(meta["schema"], refs.REFS_SCHEMA)
        self.assertEqual(meta["key"], e.key)
        self.assertEqual(meta["case"], os.path.realpath(case))
        asm = _read_bytes(os.path.join(d, "ref.asm"))
        self.assertEqual(meta["asm"]["size"], len(asm))
        self.assertEqual(meta["asm"]["sha256"], refs.sha256_bytes(asm))
        self.assertEqual(meta["ir"]["sha256"], refs.sha256_bytes(e.ir))


class IntegrityTests(_Base):
    def test_concurrent_get_builds_once(self):
        case = self.case("a.py", "x = 1" + chr(10))
        p = self.pack()

        def one(_):
            return p.get(case, 0, True)

        with ThreadPoolExecutor(max_workers=8) as ex:
            entries = list(ex.map(one, range(8)))
        self.assertEqual(self.calls(), 2)
        self.assertEqual(p.snapshot()["built"], 1)
        self.assertEqual(p.snapshot()["hit"], 7)
        self.assertEqual(len({e.asm for e in entries}), 1)
        self.assertEqual(len({e.ir for e in entries}), 1)
        self.assertEqual(len(self.metas()), 1)

    def test_imports_are_not_cached(self):
        case = self.case("imp.py", "import os" + chr(10))
        p = self.pack()
        e = p.get(case, 0, True)
        self.assertFalse(e.cacheable)
        self.assertEqual(e.reason, "imports")
        self.assertIsNone(p.lookup(case, 0, True))
        self.assertEqual(self.metas(), [])
        p.get(case, 0, True)
        self.assertEqual(self.calls(), 4)
        self.assertEqual(p.snapshot()["uncacheable"], 2)

    def test_inline_import_not_cached(self):
        for text in ("x = 0; import sibling", "if True: from sibling import y"):
            self.assertTrue(refs.detect_imports(text))

    def test_corrupt_blob_is_repaired(self):
        case = self.case("a.py", "x = 1" + chr(10))
        p = self.pack()
        e1 = p.get(case, 0, True)
        asm_path = os.path.join(os.path.dirname(self.metas()[0]), "ref.asm")
        _write(asm_path, "broken", 0o644)
        e2 = p.get(case, 0, True)
        self.assertEqual(self.calls(), 4)
        self.assertEqual(e2.asm, e1.asm)
        self.assertGreaterEqual(p.snapshot()["corrupt"], 1)
        self.assertEqual(len(self.metas()), 1)

    def test_corrupt_meta_is_repaired(self):
        case = self.case("a.py", "x = 1" + chr(10))
        p = self.pack()
        e1 = p.get(case, 0, True)
        _write(self.metas()[0], "{not json", 0o644)
        e2 = p.get(case, 0, True)
        self.assertEqual(self.calls(), 4)
        self.assertEqual(e2.asm, e1.asm)
        with open(self.metas()[0], "r", encoding="utf-8") as f:
            json.load(f)

    def test_asm_failure_is_not_cached(self):
        case = self.case("asmerr_a.py", "x = 1" + chr(10))
        p = self.pack()
        with self.assertRaises(refs.RefBuildError) as cm:
            p.get(case, 0, True)
        self.assertEqual(cm.exception.kind, "stage0_fail")
        self.assertEqual(self.calls(), 1)
        self.assertEqual(self.metas(), [])
        self.assertEqual(p.snapshot()["fail"], 1)

    def test_ir_failure_is_not_cached(self):
        case = self.case("irerr_a.py", "x = 1" + chr(10))
        p = self.pack()
        with self.assertRaises(refs.RefBuildError) as cm:
            p.get(case, 0, True)
        self.assertEqual(cm.exception.kind, "stage0_ir_fail")
        self.assertEqual(self.calls(), 2)
        self.assertEqual(self.metas(), [])

    def test_no_tmp_leftovers(self):
        case = self.case("a.py", "x = 1" + chr(10))
        p = self.pack()
        p.get(case, 0, True)
        self.assertEqual(os.listdir(os.path.join(self.cache, "tmp")), [])


class EnvTests(_Base):
    def test_contract_env_applied(self):
        case = self.case("a.py", "x = 1" + chr(10))
        with mock.patch.dict(os.environ, dict(BASE_ENV, PYADAMAS_NO_RA="9",
                                             FAKE_STAGE0_LOG=self.log,
                                             FAKE_STAGE0_MARK="m")):
            p = refs.RefPack(self.stage0, self.cache, root=self.tmp,
                             env_mode="contract")
        e = p.get(case, 0, True)
        text = e.asm.decode("utf-8", "replace")
        self.assertIn("NO_RA=1", text)
        self.assertNotIn("NO_RA=9", text)
        self.assertIn("CANON_IR_TEXT=1", text)
        self.assertIn("STDLIB=" + os.path.join(self.tmp, "stdlib"), text)
        self.assertEqual(p.snapshot()["contract"], "contract")

    def test_inherit_env_is_verbatim(self):
        case = self.case("a.py", "x = 1" + chr(10))
        env = self.env(PYADAMAS_NO_RA="9", CANON_IR_TEXT="0")
        p = refs.RefPack(self.stage0, self.cache, env=env, env_mode="inherit")
        e = p.get(case, 0, True)
        text = e.asm.decode("utf-8", "replace")
        self.assertIn("NO_RA=9", text)
        self.assertIn("CANON_IR_TEXT=0", text)
        self.assertIn("STDLIB=|", text)
        self.assertEqual(p.snapshot()["contract"], "shell")

    def test_contract_tag_and_extra_env(self):
        case = self.case("a.py", "x = 1" + chr(10))
        base = dict(BASE_ENV, CANON_IR_TEXT="1")
        base.update(refs.CONTRACT_ENV)
        p1 = refs.RefPack(self.stage0, self.cache, env=base, env_mode="inherit")
        self.assertEqual(p1.snapshot()["contract"], "contract")
        extra = dict(base, PYADAMAS_EXTRA_SWITCH="1")
        p2 = refs.RefPack(self.stage0, self.cache, env=extra, env_mode="inherit")
        self.assertNotEqual(p1.key_for(case, 0, True)[0], p2.key_for(case, 0, True)[0])


class CanonicalIntegrationTests(_Base):
    def setUp(self):
        super().setUp()
        self.shim = _write(os.path.join(self.tmp, "seed_shim.py"),
                           SEED_SHIM_SRC, 0o755)

    def test_canonical_one_uses_refpack(self):
        case = self.case("params.py", "x = 1" + chr(10))
        tmpd = os.path.join(self.tmp, "work")
        os.makedirs(tmpd, exist_ok=True)
        paths = {"seed": self.shim, "stage0": self.stage0}
        with mock.patch.dict(os.environ, {"FAKE_STAGE0": self.stage0,
                                          "FAKE_STAGE0_LOG": self.log,
                                          "FAKE_STAGE0_MARK": "m"}):
            pack = refs.RefPack(self.stage0, self.cache,
                                env=refs.contract_env(ROOT), env_mode="inherit")
            ok, kind, detail = verify.canonical_one(case, paths, tmpd, pack)
            self.assertTrue(ok, "%s: %s" % (kind, detail))
            self.assertEqual(kind, "ok")
            ok2, kind2, _ = verify.canonical_one(case, paths, tmpd, pack)
            self.assertTrue(ok2, kind2)
            self.assertTrue(verify.canonical_o2_one(case, paths, tmpd, pack))
        self.assertGreaterEqual(pack.snapshot()["hit"], 1)

    def test_canonical_one_without_refpack_still_works(self):
        case = self.case("params.py", "x = 1" + chr(10))
        tmpd = os.path.join(self.tmp, "work")
        os.makedirs(tmpd, exist_ok=True)
        paths = {"seed": self.shim, "stage0": self.stage0}
        with mock.patch.dict(os.environ, {"FAKE_STAGE0": self.stage0,
                                          "FAKE_STAGE0_MARK": "m"}):
            ok, kind, detail = verify.canonical_one(case, paths, tmpd, None)
        self.assertTrue(ok, "%s: %s" % (kind, detail))


class PregenTests(_Base):
    def cases(self):
        d = os.path.join(self.tmp, "pcases")
        _write(os.path.join(d, "a.py"), "x = 1" + chr(10))
        _write(os.path.join(d, "b.py"), "import os" + chr(10))
        return d

    def run_refs(self, cases, out, cache, extra=()):
        cmd = [sys.executable, os.path.join(TOOLS, "selfhost_refs.py"),
               "--stage0", self.stage0, "--cases", cases, "--cache", cache,
               "--out", out, "--jobs", "2", "--opt", "0"] + list(extra)
        return subprocess.run(cmd, env=self.env(FAKE_STAGE0_MARK="shell-mark",
                                                PYADAMAS_NO_RA="weird",
                                                PYADAMAS_STDLIB="/ambient/stdlib"),
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              text=True)

    def test_pregen_outputs_cache_and_env_inheritance(self):
        cases = self.cases()
        out = os.path.join(self.tmp, "out")
        cache = os.path.join(self.tmp, "pcache")
        p = self.run_refs(cases, out, cache)
        self.assertEqual(p.returncode, 0, p.stderr)
        for name in ("a.py", "b.py"):
            asm = _read(os.path.join(out, name + ".asm"))
            ir = _read(os.path.join(out, name + ".ir"))
            self.assertIn("MODE=asm", asm)
            self.assertIn("MODE=ir", ir)
            self.assertIn("MARK=shell-mark", asm)
            self.assertIn("NO_RA=weird", asm)
            self.assertIn("STDLIB=/ambient/stdlib", asm)
        self.assertEqual(self.calls(), 4)
        self.assertEqual(len(glob.glob(os.path.join(cache, "refs", "*", "*",
                                               "meta.json"))), 1)
        p2 = self.run_refs(cases, out, cache)
        self.assertEqual(p2.returncode, 0, p2.stderr)
        self.assertEqual(self.calls(), 6)

    def test_names_stem(self):
        cases = self.cases()
        out = os.path.join(self.tmp, "out_stem")
        p = self.run_refs(cases, out, os.path.join(self.tmp, "c_stem"),
                          extra=("--names", "stem"))
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertTrue(os.path.exists(os.path.join(out, "a.asm")))
        self.assertTrue(os.path.exists(os.path.join(out, "a.ir")))
        self.assertFalse(os.path.exists(os.path.join(out, "a.py.asm")))

    def test_switch_verify_pregen_alias(self):
        cases = self.cases()
        out = os.path.join(self.tmp, "out_alias")
        cache = os.path.join(self.tmp, "c_alias")
        cmd = [sys.executable, os.path.join(TOOLS, "selfhost_switch_verify.py"),
               "--stage0", self.stage0, "--cases", cases, "--cache", cache,
               "--out", out, "--jobs", "2", "--opt", "0"]
        p = subprocess.run(cmd, env=self.env(FAKE_STAGE0_MARK="alias"),
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("pregen: 2/2 ok", p.stdout)
        self.assertIn("MARK=alias", _read(os.path.join(out, "a.py.asm")))
        self.assertEqual(len(glob.glob(os.path.join(cache, "refs", "*", "*",
                                               "meta.json"))), 1)

    def test_pregen_failure_exit_code(self):
        cases = os.path.join(self.tmp, "badcases")
        _write(os.path.join(cases, "asmerr_x.py"), "x = 1" + chr(10))
        out = os.path.join(self.tmp, "out_bad")
        p = self.run_refs(cases, out, os.path.join(self.tmp, "c_bad"))
        self.assertEqual(p.returncode, 1)
        self.assertIn("FAIL asmerr_x.py", p.stderr)
        self.assertFalse(os.path.exists(os.path.join(out, "asmerr_x.py.asm")))


STAGE0_REAL = os.path.join(ROOT, "build", "lead", "pyadamas")
REAL_CASE = os.path.join(ROOT, "tests", "compiler", "asm_cases", "params_add.py")


@unittest.skipUnless(os.access(STAGE0_REAL, os.X_OK) and os.path.exists(REAL_CASE),
                     "需要 build/lead/pyadamas 与 tests/compiler/asm_cases/params_add.py")
class RealStage0Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="refs-real-")
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_contract_refpack_matches_direct_stage0(self):
        pack = refs.RefPack(STAGE0_REAL, os.path.join(self.tmp, "cache"),
                            root=ROOT, env_mode="contract", timeout=180)
        e = pack.get(REAL_CASE, 0, want_ir=True)
        q = subprocess.run([STAGE0_REAL, "asm", "-O0", REAL_CASE], env=pack.env,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        r = subprocess.run([STAGE0_REAL, "ir", "-O0", REAL_CASE], env=pack.env,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertEqual(q.returncode, 0, q.stderr)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(e.asm, q.stdout)
        self.assertEqual(e.ir, r.stdout)
        self.assertIsNotNone(pack.lookup(REAL_CASE, 0, True))
        self.assertTrue(pack.get(REAL_CASE, 0, True).hit)

    def test_contract_o2_refpack_matches_direct_stage0(self):
        pack = refs.RefPack(STAGE0_REAL, os.path.join(self.tmp, "cache"),
                            root=ROOT, env_mode="contract", timeout=180)
        e = pack.get(REAL_CASE, 2, want_ir=False)
        q = subprocess.run([STAGE0_REAL, "asm", "-O2", REAL_CASE], env=pack.env,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertEqual(q.returncode, 0, q.stderr)
        self.assertEqual(e.asm, q.stdout)

    def test_real_cli_pregen_inherits_env_and_matches_direct(self):
        cases = os.path.join(self.tmp, "cases")
        os.makedirs(cases, exist_ok=True)
        case = os.path.join(cases, "params_add.py")
        shutil.copyfile(REAL_CASE, case)
        out = os.path.join(self.tmp, "out")
        cache = os.path.join(self.tmp, "cache")
        env = os.environ.copy()
        cmd = [sys.executable, os.path.join(TOOLS, "selfhost_refs.py"),
               "--stage0", STAGE0_REAL, "--cases", cases, "--cache", cache,
               "--out", out, "--jobs", "1", "--opt", "0"]
        p = subprocess.run(cmd, env=env, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        q = subprocess.run([STAGE0_REAL, "asm", "-O0", case], env=env,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        r = subprocess.run([STAGE0_REAL, "ir", "-O0", case], env=env,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertEqual(q.returncode, 0, q.stderr)
        self.assertEqual(_read_bytes(os.path.join(out, "params_add.py.asm")),
                         q.stdout)
        self.assertEqual(_read_bytes(os.path.join(out, "params_add.py.ir")),
                         r.stdout)
        metas = glob.glob(os.path.join(cache, "refs", "*", "*", "meta.json"))
        self.assertEqual(len(metas), 1)
        asm_path = os.path.join(os.path.dirname(metas[0]), "ref.asm")
        mtime = os.stat(asm_path).st_mtime_ns
        p2 = subprocess.run(cmd, env=env, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True)
        self.assertEqual(p2.returncode, 0, p2.stderr)
        self.assertEqual(os.stat(asm_path).st_mtime_ns, mtime)


if __name__ == "__main__":
    unittest.main(verbosity=2)
