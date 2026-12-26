# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：pc_pkg_store.py ——新增段：P1 内容寻址源码 store / fetch / offline / gc / file:// 镜像。
# 顺序契约：pc_base.py → pc_irfast.py → pc_cli.py → pc_mod.py → pc_pkg.py → pc_pkg_io.py → pc_pkg_store.py → pc_lto.py → pc_win.py → pc_native.py → pa_compiler.py → pc_tail.py
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由仓库种子/上一代编译器编译（见 git show selfhost-r89:selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
#
# P1 源码 store：
#   * 布局：$PYADAMAS_STORE 或 $PYADAMAS_HOME/store/v1 或
#     $PYADAMAS_CACHE_DIR/store/v1 或 ~/.local/share/pyadamas/store/v1，
#     条目在 src/sha256/<前2位>/<64位hex>/，内容为去掉 .git 的只读源码树。
#   * 写入：先复制到 store/tmp/<pid>-<seq>/，校验 tree hash 后原子 rename，
#     再把文件/目录设为只读；已有条目每次读取都重新校验 tree hash。
#   * 联网只发生在 resolve / fetch（以及缺 store 且未 --offline 的惰性构建）；
#     存在 store 条目时 build 不访问 git；--offline 禁止任何 git 拉取。
#   * file:// 镜像：PYADAMAS_MIRRORS（; 分隔，支持 file:// 前缀）指向符合
#     store 布局的目录；缺 store 时先查镜像并校验哈希，再考虑联网。
#   * gc：默认 dry-run；当前项目锁 + --root 指定的锁作为根，跳过宽限期内的条目，
#     --yes 才真正删除。

import time

PKG_STORE_GRACE_DAYS: int = 30


def pkg_store_root() -> str:
    v: str = cli_env("PYADAMAS_STORE")
    if v != "":
        return v
    h: str = cli_env("PYADAMAS_HOME")
    if h != "":
        return h + "/store/v1"
    c: str = cli_env("PYADAMAS_CACHE_DIR")
    if c != "":
        return c + "/store/v1"
    home: str = cli_env("HOME")
    if home == "":
        home = cli_env("USERPROFILE")
    if home == "":
        return cli_tmp_base() + "/pyadamas-home/store/v1"
    return home + "/.local/share/pyadamas/store/v1"


def pkg_store_hex(tree: str) -> str:
    if not pkg_valid_tree(tree):
        raise ValueError("invalid source tree hash: " + tree)
    return tree[7:71]


def pkg_store_entry(root: str, hx: str) -> str:
    return root + "/src/sha256/" + hx[0:2] + "/" + hx


def pkg_chmod_readonly(path: str) -> None:
    if os.path.isdir(path) and not os.path.islink(path):
        names: list[str] = os.listdir(path)
        i: int = 0
        while i < len(names):
            pkg_chmod_readonly(path + "/" + names[i])
            i += 1
        try:
            os.chmod(path, 365)
        except OSError:
            pass
    else:
        try:
            os.chmod(path, 292)
        except OSError:
            pass


def pkg_copy_file(src: str, dst: str) -> None:
    fi: int = os.open(src, os.O_RDONLY)
    fo: int = os.open(dst, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 438)
    while True:
        data: bytes = os.read(fi, 65536)
        if len(data) == 0:
            break
        os.write(fo, data)
    os.close(fi)
    os.close(fo)


def pkg_copy_tree(src_root: str, dst_root: str, rel: str) -> None:
    d: str = src_root
    if rel != "":
        d = src_root + "/" + rel
    names: list[str] = os.listdir(d)
    names.sort()
    i: int = 0
    while i < len(names):
        nm: str = names[i]
        i += 1
        if nm == ".git":
            continue
        r: str = nm
        if rel != "":
            r = rel + "/" + nm
        full: str = src_root + "/" + r
        if os.path.islink(full):
            raise ValueError("package contains a symbolic link: " + r)
        target: str = dst_root + "/" + r
        if os.path.isdir(full):
            os.makedirs(target, True)
            pkg_copy_tree(src_root, dst_root, r)
        else:
            pkg_copy_file(full, target)


def pkg_store_verify(entry: str, expected_tree: str) -> str:
    if not os.path.isdir(entry):
        raise ValueError("store entry is missing: " + entry)
    actual: str = pkg_tree_hash(entry)
    if actual != expected_tree:
        raise ValueError("store entry is corrupted (tree hash mismatch): " + entry +
                         " expected " + expected_tree + " got " + actual)
    return entry


def pkg_store_install(src_dir: str, expected_tree: str, root: str) -> str:
    hx: str = pkg_store_hex(expected_tree)
    final: str = pkg_store_entry(root, hx)
    if os.path.isdir(final):
        pkg_store_verify(final, expected_tree)
        return final
    if os.path.exists(final):
        raise ValueError("store path is not a directory: " + final)
    tmp_root: str = root + "/tmp"
    os.makedirs(tmp_root, True)
    staging: str = pkg_next_tmp(tmp_root)
    os.makedirs(staging, True)
    try:
        pkg_copy_tree(src_dir, staging, "")
    except ValueError as e:
        pkg_rmtree(staging)
        raise ValueError("cannot copy package into store: " + str(e))
    actual: str = pkg_tree_hash(staging)
    if actual != expected_tree:
        pkg_rmtree(staging)
        raise ValueError("source tree hash mismatch: expected " + expected_tree + " got " + actual)
    os.makedirs(os.path.dirname(final), True)
    try:
        os.rename(staging, final)
    except OSError as e:
        if os.path.isdir(final):
            pkg_rmtree(staging)
            pkg_store_verify(final, expected_tree)
            return final
        pkg_rmtree(staging)
        raise ValueError("cannot install store entry: " + str(e))
    pkg_chmod_readonly(final)
    return final


def pkg_store_get(tree: str, root: str) -> str:
    hx: str = pkg_store_hex(tree)
    entry: str = pkg_store_entry(root, hx)
    if os.path.isdir(entry):
        pkg_store_verify(entry, tree)
        return entry
    return ""


def pkg_mirror_roots() -> list[str]:
    raw: str = cli_env("PYADAMAS_MIRRORS")
    if raw == "":
        raw = cli_env("PYADAMAS_MIRROR")
    out: list[str] = []
    if raw == "":
        return out
    parts: list[str] = raw.split(";")
    i: int = 0
    while i < len(parts):
        s: str = pkg_trim(parts[i])
        i += 1
        if s == "":
            continue
        if s.startswith("file://"):
            s = s[7:len(s)]
            if len(s) >= 3 and s[0] == "/" and s[2] == ":":
                s = s[1:len(s)]
        out.append(s)
    return out


def pkg_store_find_mirror(hx: str, expected_tree: str, root: str) -> str:
    mirrors: list[str] = pkg_mirror_roots()
    i: int = 0
    while i < len(mirrors):
        m: str = mirrors[i]
        i += 1
        cand: str = m + "/src/sha256/" + hx[0:2] + "/" + hx
        if not os.path.isdir(cand):
            cand = m + "/sha256/" + hx[0:2] + "/" + hx
        if not os.path.isdir(cand):
            cand = m + "/" + hx[0:2] + "/" + hx
        if os.path.isdir(cand):
            actual: str = ""
            try:
                actual = pkg_tree_hash(cand)
            except ValueError:
                actual = ""
            if actual == expected_tree:
                return pkg_store_install(cand, expected_tree, root)
    return ""


def pkg_store_ensure_git(actual_url: str, commit: str, expected_tree: str, offline: int) -> str:
    root: str = pkg_store_root()
    hx: str = pkg_store_hex(expected_tree)
    got: str = pkg_store_get(expected_tree, root)
    if got != "":
        return got
    got = pkg_store_find_mirror(hx, expected_tree, root)
    if got != "":
        return got
    if offline != 0:
        raise ValueError("offline: package " + expected_tree + " is not in the store; run 'pyadamas fetch'")
    if not pkg_valid_commit(commit):
        raise ValueError("invalid pinned git commit: " + commit)
    tmp_root: str = root + "/tmp"
    os.makedirs(tmp_root, True)
    tmp: str = pkg_next_tmp(tmp_root)
    pkg_git_clone(actual_url, tmp)
    pkg_git_checkout(tmp, commit)
    actual: str = pkg_tree_hash(tmp)
    if actual != expected_tree:
        pkg_rmtree(tmp)
        raise ValueError("git package tree hash mismatch for commit " + commit +
                         ": expected " + expected_tree + " got " + actual +
                         " (lock may be out of date; run 'pyadamas resolve')")
    final: str = pkg_store_install(tmp, expected_tree, root)
    pkg_rmtree(tmp)
    return final


def pkg_store_resolve_git(actual_url: str, selector_kind: str, selector: str) -> tuple[str, str, str]:
    root: str = pkg_store_root()
    tmp_root: str = root + "/tmp"
    os.makedirs(tmp_root, True)
    tmp: str = pkg_next_tmp(tmp_root)
    pkg_git_clone(actual_url, tmp)
    ref: str = selector
    if selector_kind == "tag":
        ref = "refs/tags/" + selector
    commit: str = pkg_git_rev_parse(tmp, ref)
    if commit == "" or not pkg_valid_commit(commit):
        pkg_rmtree(tmp)
        raise ValueError("cannot resolve " + selector_kind + " '" + selector + "' in '" + actual_url + "'")
    pkg_git_checkout(tmp, commit)
    tree: str = pkg_tree_hash(tmp)
    final: str = pkg_store_install(tmp, tree, root)
    pkg_rmtree(tmp)
    return (commit, tree, final)


# ── 锁根 / gc ──────────────────────────────────────────────────────────

def pkg_lock_tree_hexes(text: str) -> list[str]:
    out: list[str] = []
    lines: list[str] = text.split(CLI_NL)
    i: int = 0
    while i < len(lines):
        s: str = pkg_trim(lines[i])
        i += 1
        if not s.startswith("pkg "):
            continue
        pos: int = s.find("tree=sha256:")
        if pos < 0:
            continue
        hx: str = s[pos + 12:pos + 76]
        if pkg_valid_tree("sha256:" + hx):
            out.append(hx)
    return out


def pkg_gc_add_lock_roots(lock_path: str, out: list[str]) -> None:
    if not os.path.isfile(lock_path):
        return
    txt: str = read_source(lock_path)
    got: list[str] = pkg_lock_tree_hexes(txt)
    i: int = 0
    while i < len(got):
        if got[i] not in out:
            out.append(got[i])
        i += 1


def pkg_gc_collect_roots(extra: list[str]) -> list[str]:
    out: list[str] = []
    mp: str = pkg_find_manifest_up("")
    if mp != "":
        root_dir: str = os.path.dirname(os.path.realpath(mp))
        pkg_gc_add_lock_roots(pkg_join(root_dir, PKG_LOCK_NAME), out)
    i: int = 0
    while i < len(extra):
        p: str = os.path.realpath(extra[i])
        i += 1
        if os.path.isfile(p):
            pkg_gc_add_lock_roots(p, out)
        elif os.path.isdir(p):
            pkg_gc_add_lock_roots(pkg_join(p, PKG_LOCK_NAME), out)
    return out


def cli_cmd_fetch(args: list[str], start: int) -> int:
    i: int = start
    target: str = ""
    manifest_opt: str = ""
    while i < len(args):
        a: str = args[i]
        if a == "--manifest":
            if i + 1 >= len(args):
                return cli_need_value(a)
            manifest_opt = args[i + 1]
            i += 2
            continue
        if len(a) > 1 and a.startswith("-"):
            return cli_unknown_opt(a)
        if target != "":
            cli_err("fetch: unexpected argument '" + a + "'")
            return 2
        target = a
        i += 1
    try:
        mp: str = pkg_resolve_manifest_path(target, manifest_opt)
    except ValueError as e:
        cli_err(str(e))
        return 1
    root_dir: str = os.path.dirname(os.path.realpath(mp))
    lock_path: str = pkg_join(root_dir, PKG_LOCK_NAME)
    if not os.path.isfile(lock_path):
        cli_err("pyadamas.lock is missing; run 'pyadamas resolve'")
        return 1
    try:
        rm: PkgManifest = pkg_parse_manifest(mp)
        lk: PkgLock = pkg_parse_lock(lock_path)
        res: PkgResolver = PkgResolver(root_dir, rm, lk, 1, PKG_CLI_OFFLINE[0])
        res.pkg_resolve_all()
        res.pkg_finish()
        expected: str = res.pkg_render_lock()
    except ValueError as e:
        cli_err(str(e))
        return 1
    if expected != lk.text:
        sys.stderr.write("pyadamas: error: pyadamas.lock is out of date" + CLI_NL)
        pkg_write_lock_diff(expected, lk.text)
        sys.stderr.write("note: run 'pyadamas resolve' to update pyadamas.lock" + CLI_NL)
        return 1
    count: int = 0
    i = 0
    while i < len(res.entry_order):
        e: PkgEntry = res.entries[res.entry_order[i]]
        if e.kind == "git":
            count += 1
        i += 1
    sys.stdout.write("fetched " + str(count) + " git package(s) into " + pkg_store_root() + CLI_NL)
    return 0


def cli_cmd_gc(args: list[str], start: int) -> int:
    i: int = start
    yes: int = 0
    grace_days: int = PKG_STORE_GRACE_DAYS
    roots: list[str] = []
    while i < len(args):
        a: str = args[i]
        if a == "--yes" or a == "--prune":
            if a == "--yes":
                yes = 1
            i += 1
            continue
        if a == "--grace-days":
            if i + 1 >= len(args):
                return cli_need_value(a)
            grace_days = int(args[i + 1])
            i += 2
            continue
        if a.startswith("--grace-days="):
            grace_days = int(a[13:len(a)])
            i += 1
            continue
        if a == "--root":
            if i + 1 >= len(args):
                return cli_need_value(a)
            roots.append(args[i + 1])
            i += 2
            continue
        if a.startswith("--root="):
            roots.append(a[7:len(a)])
            i += 1
            continue
        if len(a) > 1 and a.startswith("-"):
            return cli_unknown_opt(a)
        cli_err("gc: unexpected argument '" + a + "'")
        return 2
    if grace_days < 0:
        cli_err("gc: --grace-days must be >= 0")
        return 2
    root_hexes: list[str] = pkg_gc_collect_roots(roots)
    store_root: str = pkg_store_root()
    entries_dir: str = store_root + "/src/sha256"
    if not os.path.isdir(entries_dir):
        sys.stdout.write("gc: store is empty" + CLI_NL)
        return 0
    now: float = time.time()
    grace_sec: float = float(grace_days) * 86400.0
    kept: int = 0
    candidates: int = 0
    removed: int = 0
    prefixes: list[str] = os.listdir(entries_dir)
    prefixes.sort()
    pi: int = 0
    while pi < len(prefixes):
        pdir: str = entries_dir + "/" + prefixes[pi]
        pi += 1
        if not os.path.isdir(pdir):
            continue
        hxs: list[str] = os.listdir(pdir)
        hxs.sort()
        hi: int = 0
        while hi < len(hxs):
            hx: str = hxs[hi]
            hi += 1
            entry: str = pdir + "/" + hx
            if not os.path.isdir(entry):
                continue
            protected: int = 0
            if hx in root_hexes:
                protected = 1
            if protected == 0:
                try:
                    mt: float = os.path.getmtime(entry)
                except OSError:
                    mt = now
                if now - mt < grace_sec:
                    protected = 1
            if protected == 1:
                kept += 1
                continue
            candidates += 1
            if yes == 0:
                sys.stdout.write("would remove sha256:" + hx + " " + entry + CLI_NL)
            else:
                pkg_rmtree(entry)
                sys.stdout.write("removed sha256:" + hx + CLI_NL)
                removed += 1
    if yes == 0:
        sys.stdout.write("gc: kept " + str(kept) + ", would remove " + str(candidates) +
                         " (dry-run; use --yes to delete)" + CLI_NL)
    else:
        sys.stdout.write("gc: kept " + str(kept) + ", removed " + str(removed) + CLI_NL)
    return 0


def pkg_cli_dispatch(cmd: str, args: list[str], start: int) -> int:
    if cmd == "fetch":
        return cli_cmd_fetch(args, start)
    if cmd == "gc":
        return cli_cmd_gc(args, start)
    return cli_cmd_resolve(args, start)
