#!/usr/bin/env python3
"""tools/selfhost_refs.py —— stage0 参考产物包（reference pack）与直接 CLI 预生成。

用途
----
1) 作为库：RefPack 把 stage0 `asm -O0` / `ir -O0`（也支持 -O1/-O2）的逐字节产物按
   「工具链 + stage0 + 语料/依赖 + env + 契约 + 路径」缓存到磁盘，供
   tools/selfhost_switch_verify.py 的 canonical_one / canonical_o2_one 复用。
   默认不启用；只有显式给 --ref-cache（或 SELFHOST_SWITCH_REF_CACHE）才生效。
2) 作为 CLI：把指定目录下 *.py 的 ir/asm 逐字节预生成到 --out 目录
   （<basename>.ir / <basename>.asm；默认 basename 含 .py，--names stem 去掉
   扩展名），供 tools/selfhost_asm_diff.sh 直接消费。CLI 完全继承调用方 shell 的
   环境（不清理 PYADAMAS_*、不注入 CONTRACT_ENV/CANON_IR_TEXT），以保持
   asm_diff 脚本自己的完整编译语义。

缓存正确性
----------
* 键 = schema + 工具链/stage0 指纹（sha256 + size + mtime_ns + realpath）+ 源文件
  sha256/size + 绝对路径（stage0 会把 __file__ 绝对路径写进 IR/asm）+ opt +
  产物集合 + 编译相关 env（PYADAMAS_*、CANON_IR_TEXT）+ 契约标签。
* 带 import / from / __import__ / importlib 的输入依赖 stdlib 或相邻文件，
  解析依赖不保守，一律 **不缓存**（仍可预生成到 --out）。
* 按 case 加锁（进程内 threading.Lock + 跨进程 flock），临时目录整体 rename
  原子安装，meta 最后写并记录每个 blob 的 sha256/size；读时校验，损坏按 miss
  重建并记 corrupt。
* stage0 rc!=0 / timeout / 源文件在编译期间变化时不写缓存，抛 RefBuildError。

退出码（CLI）：0 全部成功；1 有用例失败；2 参数/环境错误。
"""

import argparse
import concurrent.futures
import contextlib
import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid

try:
    import fcntl
except ImportError:  # pragma: no cover - 非 POSIX 平台仅有进程内锁
    fcntl = None

NL = chr(10)
REFS_SCHEMA = "pyadamas-selfhost-refs/1"
META_NAME = "meta.json"
ASM_NAME = "ref.asm"
IR_NAME = "ref.ir"

# canonical 契约 env：与 tools/selfhost_asm_diff.sh / tools/selfhost_o2_asm_match.py 同集。
CONTRACT_ENV = {
    "PYADAMAS_NO_RA": "1", "PYADAMAS_FWD_TEMP": "0", "PYADAMAS_SLOT_FWD": "0",
    "PYADAMAS_FWD_GLOBAL": "0", "PYADAMAS_CALL_LEA": "0", "PYADAMAS_INT_TESTFUSE": "0",
    "PYADAMAS_STG_FWD": "0", "PYADAMAS_LEN_CMP": "0", "PYADAMAS_IDX_FAST": "0",
    "PYADAMAS_RA_SLOTALIAS": "0", "PYADAMAS_EXIT_DEC_ELIDE": "0",
    "PYADAMAS_STR_INT_INLINE": "1", "PYADAMAS_I2S_RANGE": "0", "PYADAMAS_TYPE_TAGS": "0",
}

# 编译语义相关的环境变量：PYADAMAS_* 全部 + 显式 IR 文本开关。
_ENV_EXTRA = ("CANON_IR_TEXT",)

# Also cover inline suites, semicolon-separated imports and line continuations.
_IMPORT_RE = re.compile(r"\b(?:import|from)\b")
_DYNAMIC_IMPORT_RE = re.compile(r"__import__\s*\(|\bimportlib\b")


class RefError(Exception):
    """参数/环境错误（CLI 退出码 2）。"""


class RefBuildError(RefError):
    """stage0 生成失败；kind 与 selfhost_switch_verify 的失败分类兼容。"""

    def __init__(self, kind, detail="", rc=None, stderr=b""):
        super().__init__("%s: %s" % (kind, detail))
        self.kind = kind
        self.detail = detail
        self.rc = rc
        self.stderr = stderr


class RefEntry:
    """一次参考生成的结果（asm 必有，ir 视 want_ir）。"""

    __slots__ = ("asm", "ir", "key", "hit", "cacheable", "reason")

    def __init__(self, asm, ir=None, key="", hit=False, cacheable=True, reason=""):
        self.asm = asm
        self.ir = ir
        self.key = key
        self.hit = hit
        self.cacheable = cacheable
        self.reason = reason


# ---- 环境 ----


def clean_env(root):
    """去掉全部 PYADAMAS_*，指向仓库 stdlib（与 switch_verify 旧口径一致）。"""
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYADAMAS_")}
    env["PYADAMAS_STDLIB"] = os.path.join(root, "stdlib")
    return env


def contract_env(root):
    env = clean_env(root)
    env.update(CONTRACT_ENV)
    env["CANON_IR_TEXT"] = "1"
    return env


def seed_env(root):
    env = clean_env(root)
    env["CANON_IR_TEXT"] = "1"
    return env


def inherit_env():
    """直接 CLI 用：原样继承调用方 shell 环境，不增不减。"""
    return dict(os.environ)


def env_pairs(env):
    return {k: v for k, v in env.items()
            if k.startswith("PYADAMAS_") or k in _ENV_EXTRA}


def contract_tag(env):
    """有效 env 是否恰好落在 canonical 契约上（仅供键/报告分类）。"""
    if env.get("CANON_IR_TEXT") != "1":
        return "shell"
    for k, v in CONTRACT_ENV.items():
        if env.get(k) != v:
            return "shell"
    return "contract"


# ---- 通用 ----


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(1 << 20)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def first_line(data):
    text = data.decode("utf-8", "replace") if isinstance(data, bytes) else str(data)
    for ln in text.splitlines():
        if ln.strip():
            return ln.strip()
    return ""


def detect_imports(source):
    """保守判定「依赖不确定」：出现 import/from/__import__/importlib 即 True。"""
    if isinstance(source, str):
        source = source.encode("utf-8")
    text = source.decode("utf-8", "replace")
    return bool(_IMPORT_RE.search(text) or _DYNAMIC_IMPORT_RE.search(text))


def stage0_identity(stage0):
    st = os.stat(stage0)
    return {
        "path": os.path.realpath(stage0),
        "sha256": sha256_file(stage0),
        "size": st.st_size,
        "mtime_ns": st.st_mtime_ns,
    }


def _fsync_dir(path):
    try:
        fd = os.open(path, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def atomic_write(path, data):
    """同目录 temp + fsync + os.replace（单文件原子写）。"""
    path = os.path.abspath(path)
    d = os.path.dirname(path)
    os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", dir=d)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        try:
            if os.path.exists(tmp):
                os.unlink(tmp)
        except OSError:
            pass
    _fsync_dir(d)


def _run_stage0(stage0, mode, case, opt, env, timeout):
    cmd = [stage0, mode, "-O%d" % int(opt), case]
    if os.name == "nt" and stage0.endswith(".py"):
        cmd = [sys.executable] + cmd
    try:
        p = subprocess.run(cmd, env=env, timeout=timeout, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE)
    except subprocess.TimeoutExpired:
        raise RefBuildError("timeout", "%s %s 超时（%ss）" % (mode, os.path.basename(case), timeout))
    except OSError as e:
        raise RefBuildError("exec_fail", str(e))
    if p.returncode != 0:
        kind = "stage0_fail" if mode == "asm" else "stage0_ir_fail"
        raise RefBuildError(kind, first_line(p.stderr) or ("rc=%d" % p.returncode),
                            rc=p.returncode, stderr=p.stderr)
    return p.stdout


def generate_ref(stage0, case, opt=0, env=None, want_ir=True, timeout=120):
    """不读写的直接生成（预生成无 cache 模式使用）。"""
    env = inherit_env() if env is None else dict(env)
    case = os.path.realpath(os.path.abspath(case))
    with open(case, "rb") as f:
        source = f.read()
    imports = detect_imports(source)
    asm = _run_stage0(stage0, "asm", case, opt, env, timeout)
    ir = _run_stage0(stage0, "ir", case, opt, env, timeout) if want_ir else None
    entry = RefEntry(asm=asm, ir=ir, cacheable=not imports,
                     reason="imports" if imports else "")
    return entry


# ---- 参考包 ----


class RefPack:
    """stage0 参考产物包：按 case 原子落盘 + 加锁 + 校验。

    env_mode="contract" 时按 canonical 契约构造 env（root 必填）；"inherit" 时
    原样使用传入 env（缺省 os.environ），供直接 CLI 保持 shell 语义。
    """

    def __init__(self, stage0, cache_dir, *, root=None, env=None, env_mode="contract",
                 timeout=120):
        stage0 = os.path.abspath(stage0)
        if not (os.path.isfile(stage0) and os.access(stage0, os.X_OK)):
            raise RefError("stage0 不可执行: %s" % stage0)
        if env is None:
            if env_mode == "contract":
                if root is None:
                    raise RefError("env_mode=contract 需要 root")
                env = contract_env(root)
            elif env_mode == "inherit":
                env = inherit_env()
            else:
                raise RefError("未知 env_mode: %r" % (env_mode,))
        if cache_dir is None:
            raise RefError("RefPack 需要 cache_dir")
        self.stage0 = stage0
        self.env = dict(env)
        self.timeout = timeout
        self.cache_dir = os.path.abspath(cache_dir)
        self._stage0_id = stage0_identity(stage0)
        self._env_pairs = env_pairs(self.env)
        self._contract = contract_tag(self.env)
        self._refs_dir = os.path.join(self.cache_dir, "refs")
        self._locks_dir = os.path.join(self.cache_dir, "locks")
        self._tmp_dir = os.path.join(self.cache_dir, "tmp")
        for d in (self._refs_dir, self._locks_dir, self._tmp_dir):
            os.makedirs(d, exist_ok=True)
        self._init_schema()
        self._sweep_tmp()
        self._stats = {"hit": 0, "miss": 0, "built": 0, "uncacheable": 0,
                       "corrupt": 0, "fail": 0, "store_fail": 0}
        self._stats_lock = threading.Lock()
        self._thread_locks = {}
        self._thread_locks_guard = threading.Lock()

    # -- 缓存目录/锁 --

    def _init_schema(self):
        path = os.path.join(self.cache_dir, "CACHE_SCHEMA.json")
        payload = {"schema": REFS_SCHEMA, "created_by": "tools/selfhost_refs.py"}
        if os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    got = json.load(f).get("schema")
            except (OSError, ValueError, AttributeError):
                got = None
            if got != REFS_SCHEMA:
                raise RefError("缓存目录 schema 不符（%s != %s）: %s" %
                               (got, REFS_SCHEMA, self.cache_dir))
            return
        atomic_write(path, (json.dumps(payload, ensure_ascii=False) + NL).encode("utf-8"))

    def _sweep_tmp(self, max_age=3600):
        now = time.time()
        try:
            names = os.listdir(self._tmp_dir)
        except OSError:
            return
        for name in names:
            p = os.path.join(self._tmp_dir, name)
            try:
                if now - os.path.getmtime(p) > max_age:
                    shutil.rmtree(p, ignore_errors=True)
            except OSError:
                pass
        # 目录交换中途崩溃可能留下 <key>.old-<id>；按龄清理（不影响新鲜 entry）。
        for p in glob.glob(os.path.join(self._refs_dir, "*", "*.old-*")):
            try:
                if now - os.path.getmtime(p) > max_age:
                    shutil.rmtree(p, ignore_errors=True)
            except OSError:
                pass

    def _entry_dir(self, key):
        return os.path.join(self._refs_dir, key[:2], key)

    def _lock_path(self, key):
        return os.path.join(self._locks_dir, key[:2], key + ".lock")

    def _thread_lock(self, key):
        with self._thread_locks_guard:
            return self._thread_locks.setdefault(key, threading.Lock())

    @contextlib.contextmanager
    def _case_lock(self, key):
        tlock = self._thread_lock(key)
        with tlock:
            path = self._lock_path(key)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            fd = os.open(path, os.O_CREAT | os.O_RDWR, 0o644)
            try:
                if fcntl is not None:
                    fcntl.flock(fd, fcntl.LOCK_EX)
                yield
            finally:
                if fcntl is not None:
                    try:
                        fcntl.flock(fd, fcntl.LOCK_UN)
                    except OSError:
                        pass
                os.close(fd)

    # -- 键 --

    def _source(self, case):
        # Pass the same spelling to stage0 as the ordinary harness, even for symlinks.
        path = os.path.abspath(case)
        with open(path, "rb") as f:
            source = f.read()
        imports = detect_imports(source)
        return path, source, imports

    def key_for(self, case, opt=0, want_ir=True):
        """返回 (key, cacheable, imports, path, source_sha256)。"""
        path, source, imports = self._source(case)
        return self._key(path, source, imports, opt, want_ir)

    def _key(self, path, source, imports, opt, want_ir):
        source_sha = sha256_bytes(source)
        descriptor = {
            "schema": REFS_SCHEMA,
            "toolchain": {"refs_schema": REFS_SCHEMA},
            "stage0": self._stage0_id,
            "case": path,
            "source_sha256": source_sha,
            "source_size": len(source),
            "opt": int(opt),
            "artifacts": ["asm"] + (["ir"] if want_ir else []),
            "env": self._env_pairs,
            "contract": self._contract,
            "deps": {"imports": imports},
        }
        raw = json.dumps(descriptor, ensure_ascii=False, sort_keys=True).encode("utf-8")
        return sha256_bytes(raw), (not imports), imports, path, source_sha

    # -- 读/校验 --

    def _read_blob(self, d, rec):
        if not isinstance(rec, dict):
            return None
        name = rec.get("name")
        if not isinstance(name, str) or os.path.basename(name) != name:
            return None
        path = os.path.join(d, name)
        try:
            with open(path, "rb") as f:
                data = f.read()
        except OSError:
            return None
        if rec.get("size") != len(data):
            return None
        if rec.get("sha256") != sha256_bytes(data):
            return None
        return data

    def _read_entry(self, key, want_ir):
        d = self._entry_dir(key)
        try:
            with open(os.path.join(d, META_NAME), "rb") as f:
                raw = f.read()
        except FileNotFoundError:
            return None, "missing"
        except OSError:
            return None, "corrupt"
        try:
            meta = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return None, "corrupt"
        if not isinstance(meta, dict):
            return None, "corrupt"
        if meta.get("schema") != REFS_SCHEMA or meta.get("key") != key:
            return None, "corrupt"
        if want_ir and not meta.get("ir"):
            return None, "stale"
        asm = self._read_blob(d, meta.get("asm"))
        if asm is None:
            return None, "corrupt"
        ir = None
        if meta.get("ir"):
            ir = self._read_blob(d, meta["ir"])
            if ir is None:
                return None, "corrupt"
        return RefEntry(asm=asm, ir=ir, key=key, hit=True), "ok"

    def lookup(self, case, opt=0, want_ir=True):
        """无锁只读查询；未命中/依赖不确定/损坏均返回 None。"""
        try:
            key, cacheable, _imports, _path, _sha = self.key_for(case, opt, want_ir)
        except OSError:
            return None
        if not cacheable:
            return None
        entry, _status = self._read_entry(key, want_ir)
        return entry

    # -- 写/安装 --

    def _remove_entry(self, key):
        shutil.rmtree(self._entry_dir(key), ignore_errors=True)

    def _write_fsync(self, path, data):
        with open(path, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())

    def _store(self, key, entry, case, opt, source_sha, imports):
        os.makedirs(self._tmp_dir, exist_ok=True)
        tmpdir = tempfile.mkdtemp(prefix=".entry-", dir=self._tmp_dir)
        old = None
        try:
            asm_rec = {"name": ASM_NAME, "size": len(entry.asm),
                       "sha256": sha256_bytes(entry.asm)}
            self._write_fsync(os.path.join(tmpdir, ASM_NAME), entry.asm)
            ir_rec = None
            if entry.ir is not None:
                ir_rec = {"name": IR_NAME, "size": len(entry.ir),
                          "sha256": sha256_bytes(entry.ir)}
                self._write_fsync(os.path.join(tmpdir, IR_NAME), entry.ir)
            meta = {
                "schema": REFS_SCHEMA,
                "key": key,
                "created_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                "stage0": self._stage0_id,
                "case": case,
                "opt": int(opt),
                "env": self._env_pairs,
                "contract": self._contract,
                "source_sha256": source_sha,
                "imports": imports,
                "asm": asm_rec,
                "ir": ir_rec,
            }
            self._write_fsync(os.path.join(tmpdir, META_NAME),
                              (json.dumps(meta, ensure_ascii=False, indent=1,
                                          sort_keys=True) + NL).encode("utf-8"))
            final = self._entry_dir(key)
            os.makedirs(os.path.dirname(final), exist_ok=True)
            if os.path.exists(final):
                old = final + ".old-" + uuid.uuid4().hex[:8]
                os.rename(final, old)
            try:
                os.rename(tmpdir, final)
                tmpdir = None
            except OSError:
                if old is not None and not os.path.exists(final):
                    os.rename(old, final)
                    old = None
                raise
            if old is not None:
                shutil.rmtree(old, ignore_errors=True)
            _fsync_dir(os.path.dirname(final))
        finally:
            if tmpdir is not None and os.path.isdir(tmpdir):
                shutil.rmtree(tmpdir, ignore_errors=True)

    # -- 构建 --

    def _bump(self, name):
        with self._stats_lock:
            self._stats[name] = self._stats.get(name, 0) + 1

    def _build(self, case, opt, want_ir, source_sha):
        try:
            asm = _run_stage0(self.stage0, "asm", case, opt, self.env, self.timeout)
            ir = None
            if want_ir:
                ir = _run_stage0(self.stage0, "ir", case, opt, self.env, self.timeout)
            if source_sha is not None:
                try:
                    with open(case, "rb") as f:
                        now = sha256_bytes(f.read())
                except OSError as e:
                    raise RefBuildError("source_read_fail", str(e))
                if now != source_sha:
                    raise RefBuildError("source_changed", "源文件在编译期间被修改")
        except RefBuildError:
            self._bump("fail")
            raise
        self._bump("built")
        return RefEntry(asm=asm, ir=ir)

    def get(self, case, opt=0, want_ir=True):
        """命中则返回缓存，否则按 case 加锁生成并原子落盘。"""
        try:
            key, cacheable, imports, path, source_sha = self.key_for(case, opt, want_ir)
        except OSError as e:
            self._bump("fail")
            raise RefBuildError("source_read_fail", str(e))
        if not cacheable:
            self._bump("uncacheable")
            entry = self._build(path, opt, want_ir, source_sha)
            entry.cacheable = False
            entry.reason = "imports"
            entry.key = key
            return entry
        entry, status = self._read_entry(key, want_ir)
        if entry is not None:
            self._bump("hit")
            return entry
        corrupt_seen = (status == "corrupt")
        with self._case_lock(key):
            entry, status2 = self._read_entry(key, want_ir)
            if entry is not None:
                self._bump("hit")
                return entry
            if status2 == "corrupt" or corrupt_seen:
                self._bump("corrupt")
                self._remove_entry(key)
            self._bump("miss")
            entry = self._build(path, opt, want_ir, source_sha)
            try:
                self._store(key, entry, path, opt, source_sha, imports)
            except OSError as e:
                self._bump("store_fail")
                entry.reason = "cache_write_fail: %s" % e
            entry.key = key
            return entry

    def snapshot(self):
        with self._stats_lock:
            stats = dict(self._stats)
        stats["cache_dir"] = self.cache_dir
        stats["stage0_sha256"] = self._stage0_id["sha256"]
        stats["contract"] = self._contract
        return stats


# ---- 预生成 ----


def out_stem(case, names="basename"):
    base = os.path.basename(case)
    if names == "stem":
        base = os.path.splitext(base)[0]
    return base


def pregen(stage0, cases_dir, out_dir, cache_dir=None, jobs=8, opt=0,
           names="basename", timeout=120, env=None):
    """把 cases_dir/*.py 的 ir/asm 预生成到 out_dir；可选同时填充参考包。"""
    stage0 = os.path.abspath(stage0)
    if not (os.path.isfile(stage0) and os.access(stage0, os.X_OK)):
        raise RefError("stage0 不可执行: %s" % stage0)
    cases_dir = os.path.abspath(cases_dir)
    cases = sorted(glob.glob(os.path.join(cases_dir, "*.py")))
    if not cases:
        raise RefError("目录下没有 *.py: %s" % cases_dir)
    out_dir = os.path.abspath(out_dir)
    os.makedirs(out_dir, exist_ok=True)
    env = inherit_env() if env is None else dict(env)
    pack = None
    if cache_dir:
        pack = RefPack(stage0, cache_dir, env=env, env_mode="inherit", timeout=timeout)

    def one(case):
        name = os.path.basename(case)
        try:
            if pack is not None:
                entry = pack.get(case, opt, want_ir=True)
            else:
                entry = generate_ref(stage0, case, opt, env, want_ir=True, timeout=timeout)
        except RefBuildError as e:
            return {"case": name, "ok": False, "kind": e.kind, "detail": e.detail}
        except OSError as e:
            return {"case": name, "ok": False, "kind": "read_fail", "detail": str(e)}
        base = os.path.join(out_dir, out_stem(case, names))
        try:
            atomic_write(base + ".asm", entry.asm)
            atomic_write(base + ".ir", entry.ir)
        except OSError as e:
            return {"case": name, "ok": False, "kind": "write_fail", "detail": str(e)}
        return {"case": name, "ok": True, "kind": "ok", "hit": entry.hit,
                "cacheable": entry.cacheable, "reason": entry.reason,
                "asm": base + ".asm", "ir": base + ".ir"}

    results = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, int(jobs))) as ex:
        futs = [ex.submit(one, c) for c in cases]
        for fut in concurrent.futures.as_completed(futs):
            try:
                results.append(fut.result())
            except Exception as e:  # pragma: no cover - 防御
                results.append({"case": "?", "ok": False, "kind": "internal",
                                "detail": repr(e)})
    failed = [r for r in results if not r["ok"]]
    ok = [r for r in results if r["ok"]]
    summary = {
        "cases": len(cases),
        "ok": len(ok),
        "fail": len(failed),
        "hits": sum(1 for r in ok if r.get("hit")),
        "uncacheable": sum(1 for r in ok if not r.get("cacheable", True)),
        "out_dir": out_dir,
        "cache_dir": pack.cache_dir if pack is not None else None,
        "jobs": max(1, int(jobs)),
        "opt": int(opt),
        "names": names,
        "failed": {r["case"]: "%s: %s" % (r["kind"], r["detail"]) for r in failed},
        "results": results,
    }
    if pack is not None:
        summary["cache_stats"] = pack.snapshot()
    return summary


# ---- CLI ----


def main(argv=None):
    ap = argparse.ArgumentParser(
        prog="selfhost_refs.py",
        description="stage0 参考产物包 / 直接 CLI 预生成（继承 shell 环境）")
    ap.add_argument("--stage0", required=True, help="stage0 编译器（pyadamas）路径")
    ap.add_argument("--cases", required=True, help="用例目录（只取顶层 *.py）")
    ap.add_argument("--out", required=True, help="输出目录（<basename>.ir / .asm）")
    ap.add_argument("--cache", default=None, help="参考包缓存目录（可选；imports 不缓存）")
    ap.add_argument("--jobs", type=int, default=8)
    ap.add_argument("--opt", type=int, default=0, choices=(0, 1, 2))
    ap.add_argument("--names", choices=("basename", "stem"), default="basename",
                    help="默认 basename 含 .py（foo.py.ir）；stem 去掉扩展名（foo.ir）")
    ap.add_argument("--timeout", type=int, default=120)
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args(argv)
    try:
        summary = pregen(args.stage0, args.cases, args.out, cache_dir=args.cache,
                         jobs=args.jobs, opt=args.opt, names=args.names,
                         timeout=args.timeout)
    except (RefError, OSError) as e:
        sys.stderr.write("selfhost_refs: %s%s" % (e, NL))
        return 2
    for name, detail in sorted(summary["failed"].items()):
        sys.stderr.write("FAIL %s: %s%s" % (name, detail, NL))
    if not args.quiet:
        extra = ""
        if summary.get("cache_stats"):
            st = summary["cache_stats"]
            extra = "（cache hit=%d miss=%d uncacheable=%d corrupt=%d）" % (
                st["hit"], st["miss"], st["uncacheable"], st["corrupt"])
        sys.stdout.write("selfhost_refs: %d/%d ok%s → %s%s" % (
                         summary["ok"], summary["cases"], extra, summary["out_dir"], NL))
    return 0 if summary["fail"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
