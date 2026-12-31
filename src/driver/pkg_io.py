# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).

def pkg_run_cmd(cmd: str) -> tuple[int, str, str]:
    # Private exclusive temp directory avoids predictable /tmp output paths.
    td: str = cli_tmp_dir("pkg")
    outp: str = td + "/out"
    errp: str = td + "/err"
    full: str = cmd + " > " + cli_shq(outp) + " 2> " + cli_shq(errp)
    w: int = os.system(cli_win_wrap_cmd(full))
    out: str = ""
    err: str = ""
    if os.path.isfile(outp):
        fo = open(outp, "r")
        out = fo.read()
        fo.close()
    if os.path.isfile(errp):
        fe = open(errp, "r")
        err = fe.read()
        fe.close()
    cli_tmp_clean(td)
    return (w, out, err)

def pkg_rotr32(x: int, n: int) -> int:
    y: int = x & 4294967295
    return ((y >> n) | (y << (32 - n))) & 4294967295


def pkg_sha256_hex(data: bytes) -> str:
    k: list[int] = [
        1116352408, 1899447441, 3049323471, 3921009573,
        961987163, 1508970993, 2453635748, 2870763221,
        3624381080, 310598401, 607225278, 1426881987,
        1925078388, 2162078206, 2614888103, 3248222580,
        3835390401, 4022224774, 264347078, 604807628,
        770255983, 1249150122, 1555081692, 1996064986,
        2554220882, 2821834349, 2952996808, 3210313671,
        3336571891, 3584528711, 113926993, 338241895,
        666307205, 773529912, 1294757372, 1396182291,
        1695183700, 1986661051, 2177026350, 2456956037,
        2730485921, 2820302411, 3259730800, 3345764771,
        3516065817, 3600352804, 4094571909, 275423344,
        430227734, 506948616, 659060556, 883997877,
        958139571, 1322822218, 1537002063, 1747873779,
        1955562222, 2024104815, 2227730452, 2361852424,
        2428436474, 2756734187, 3204031479, 3329325298,
    ]
    h: list[int] = [
        1779033703, 3144134277, 1013904242, 2773480762,
        1359893119, 2600822924, 528734635, 1541459225,
    ]
    msg: list[int] = []
    i: int = 0
    while i < len(data):
        msg.append(data[i])
        i += 1
    nbytes: int = len(data)
    msg.append(128)
    while len(msg) % 64 != 56:
        msg.append(0)
    bitlen: int = nbytes * 8
    i = 7
    while i >= 0:
        msg.append((bitlen >> (8 * i)) & 255)
        i -= 1
    off: int = 0
    while off < len(msg):
        w: list[int] = []
        j: int = 0
        while j < 16:
            base: int = off + j * 4
            w.append((msg[base] << 24) | (msg[base + 1] << 16) |
                     (msg[base + 2] << 8) | msg[base + 3])
            j += 1
        while j < 64:
            w15: int = w[j - 15]
            w2: int = w[j - 2]
            s0: int = pkg_rotr32(w15, 7) ^ pkg_rotr32(w15, 18) ^ (w15 >> 3)
            s1: int = pkg_rotr32(w2, 17) ^ pkg_rotr32(w2, 19) ^ (w2 >> 10)
            w.append((w[j - 16] + s0 + w[j - 7] + s1) & 4294967295)
            j += 1
        a: int = h[0]
        b: int = h[1]
        c: int = h[2]
        d: int = h[3]
        e: int = h[4]
        f: int = h[5]
        g: int = h[6]
        hh: int = h[7]
        i = 0
        while i < 64:
            s1b: int = pkg_rotr32(e, 6) ^ pkg_rotr32(e, 11) ^ pkg_rotr32(e, 25)
            ch: int = (e & f) ^ ((~e) & g)
            t1: int = (hh + s1b + ch + k[i] + w[i]) & 4294967295
            s0b: int = pkg_rotr32(a, 2) ^ pkg_rotr32(a, 13) ^ pkg_rotr32(a, 22)
            maj: int = (a & b) ^ (a & c) ^ (b & c)
            t2: int = (s0b + maj) & 4294967295
            hh = g
            g = f
            f = e
            e = (d + t1) & 4294967295
            d = c
            c = b
            b = a
            a = (t1 + t2) & 4294967295
            i += 1
        h[0] = (h[0] + a) & 4294967295
        h[1] = (h[1] + b) & 4294967295
        h[2] = (h[2] + c) & 4294967295
        h[3] = (h[3] + d) & 4294967295
        h[4] = (h[4] + e) & 4294967295
        h[5] = (h[5] + f) & 4294967295
        h[6] = (h[6] + g) & 4294967295
        h[7] = (h[7] + hh) & 4294967295
        off += 64
    hx: str = "0123456789abcdef"
    out: str = ""
    i = 0
    while i < 8:
        v: int = h[i]
        j = 7
        while j >= 0:
            out += hx[(v >> (4 * j)) & 15]
            j -= 1
        i += 1
    return out


def pkg_walk_files(root: str, rel: str, out: list[str]) -> None:
    d: str = root
    if rel != "":
        d = root + "/" + rel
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
        full: str = root + "/" + r
        if os.path.islink(full):
            raise ValueError("package contains a symbolic link: " + r)
        if os.path.isdir(full):
            pkg_walk_files(root, r, out)
        else:
            out.append(r)


def pkg_tree_hash(root: str) -> str:
    paths: list[str] = []
    pkg_walk_files(root, "", paths)
    paths.sort()
    blob: bytes = b""
    i: int = 0
    while i < len(paths):
        rel: str = paths[i]
        i += 1
        p: str = root + "/" + rel
        f = open(p, "rb")
        data: bytes = f.read()
        f.close()
        blob = blob + rel.encode() + b"\0" + str(len(data)).encode() + b"\0" + data + b"\0"
    return "sha256:" + pkg_sha256_hex(blob)


def pkg_rmtree(path: str) -> None:
    if not os.path.exists(path):
        return
    if os.path.islink(path) or not os.path.isdir(path):
        try:
            os.remove(path)
        except OSError:
            try:
                os.chmod(path, 438)
                os.remove(path)
            except OSError:
                pass
        return
    try:
        os.chmod(path, 511)
    except OSError:
        pass
    names: list[str] = os.listdir(path)
    i: int = 0
    while i < len(names):
        pkg_rmtree(path + "/" + names[i])
        i += 1
    try:
        os.rmdir(path)
    except OSError:
        try:
            os.chmod(path, 511)
            os.rmdir(path)
        except OSError:
            pass


def pkg_git_bin() -> str:
    v: str = cli_env("PYADAMAS_GIT")
    if v != "":
        return v
    return "git"


def pkg_url_safe(url: str) -> bool:
    # Reject quotes/control characters before passing URLs through the shell.
    i: int = 0
    while i < len(url):
        c: str = url[i]
        o: int = ord(c)
        if c == "\"" or c == "\n" or c == "\r" or o < 32 or o == 127:
            return False
        i += 1
    return True


def pkg_git_actual_url(decl_dir: str, url: str) -> str:
    if not pkg_url_safe(url):
        raise ValueError("git dependency url contains unsafe characters")
    if url.find("://") >= 0 or url.startswith("git@") or url.startswith("ssh:") or url.startswith("git:"):
        return url
    if pkg_is_abs_path(url):
        raise ValueError("git dependency url must be a remote URL or relative path, not an absolute path: " + url)
    return os.path.realpath(pkg_join(decl_dir, url))


def pkg_trim_output(s: str) -> str:
    return pkg_trim(s)


def pkg_first_line(s: str) -> str:
    i: int = 0
    while i < len(s):
        c: str = s[i]
        if ord(c) == 10 or ord(c) == 13:
            return s[0:i]
        i += 1
    return s


def pkg_next_tmp(cache_root: str) -> str:
    PKG_TMP_SEQ[0] = PKG_TMP_SEQ[0] + 1
    p: str = cache_root + "/.tmp-" + str(os.getpid()) + "-" + str(PKG_TMP_SEQ[0])
    if os.path.exists(p):
        pkg_rmtree(p)
    return p


def pkg_git_ref_safe(ref: str) -> bool:
    if ref == "" or ref[0] == "-":
        return False
    i: int = 0
    while i < len(ref):
        c: str = ref[i]
        o: int = ord(c)
        if o <= 32 or o >= 127:
            return False
        if c == "\"" or c == "'" or c == "\\" or c == "$" or c == "`" or c == ";" or c == "&" or c == "|":
            return False
        i += 1
    return True


def pkg_git_clone(actual_url: str, tmp: str) -> None:
    if not pkg_url_safe(actual_url):
        raise ValueError("git dependency url contains unsafe characters")
    cmd: str = (cli_tool_q(pkg_git_bin()) + " -c core.autocrlf=false -c core.eol=lf clone --quiet --no-checkout " +
                cli_shq(actual_url) + " " + cli_shq(tmp))
    r: tuple[int, str, str] = pkg_run_cmd(cmd)
    if r[0] != 0:
        msg: str = pkg_trim_output(r[2])
        pkg_rmtree(tmp)
        raise ValueError("git clone failed for '" + actual_url + "': " + msg)


def pkg_git_rev_parse(tmp: str, ref: str) -> str:
    if not pkg_git_ref_safe(ref):
        return ""
    cmd: str = (cli_tool_q(pkg_git_bin()) + " -C " + cli_shq(tmp) + " rev-parse --verify --end-of-options " +
                cli_shq(ref + "^{commit}"))
    r: tuple[int, str, str] = pkg_run_cmd(cmd)
    if r[0] != 0:
        return ""
    return pkg_first_line(pkg_trim_output(r[1]))


def pkg_git_checkout(tmp: str, commit: str) -> None:
    if not pkg_valid_commit(commit):
        raise ValueError("invalid git commit: " + commit)
    cmd: str = (cli_tool_q(pkg_git_bin()) + " -C " + cli_shq(tmp) +
                " -c core.autocrlf=false checkout --quiet --detach " + cli_shq(commit))
    r: tuple[int, str, str] = pkg_run_cmd(cmd)
    if r[0] != 0:
        msg: str = pkg_trim_output(r[2])
        pkg_rmtree(tmp)
        raise ValueError("git checkout failed for commit " + commit + ": " + msg)



def pkg_q(s: str) -> str:
    out: str = "\""
    i: int = 0
    while i < len(s):
        c: str = s[i]
        if c == "\\":
            out += "\\\\"
        elif c == "\"":
            out += "\\\""
        elif ord(c) == 10:
            out += "\\n"
        elif ord(c) == 13:
            out += "\\r"
        elif ord(c) == 9:
            out += "\\t"
        else:
            out += c
        i += 1
    return out + "\""


def pkg_split_tokens(path: str, line_no: int, line: str) -> list[str]:
    toks: list[str] = []
    cur: str = ""
    started: int = 0
    inq: int = 0
    i: int = 0
    while i < len(line):
        c: str = line[i]
        if inq == 1:
            if c == "\\":
                i += 1
                if i >= len(line):
                    pkg_err(path, line_no, i + 1, "unterminated escape in lock file")
                e: str = line[i]
                if e == "\"":
                    cur += "\""
                elif e == "\\":
                    cur += "\\"
                elif e == "n":
                    cur += chr(10)
                elif e == "r":
                    cur += chr(13)
                elif e == "t":
                    cur += chr(9)
                else:
                    cur += e
            elif c == "\"":
                inq = 0
            else:
                cur += c
        else:
            if c == " " or c == "\t" or ord(c) == 13:
                if started == 1:
                    toks.append(cur)
                    cur = ""
                    started = 0
            elif c == "\"":
                inq = 1
                started = 1
            else:
                cur += c
                started = 1
        i += 1
    if inq == 1:
        pkg_err(path, line_no, len(line) + 1, "unterminated quote in lock file")
    if started == 1:
        toks.append(cur)
    return toks


def pkg_parse_lock_pkg(path: str, line_no: int, toks: list[str]) -> PkgLockPkg:
    if len(toks) < 3:
        pkg_err(path, line_no, 1, "invalid pkg line")
    lp: PkgLockPkg = PkgLockPkg()
    nv: str = toks[1]
    at: int = nv.rfind("@")
    if at <= 0 or at >= len(nv) - 1:
        pkg_err(path, line_no, 1, "invalid package coordinate '" + nv + "'")
    lp.name = nv[0:at]
    lp.version = nv[at + 1:len(nv)]
    j: int = 2
    while j < len(toks):
        tok: str = toks[j]
        j += 1
        eq: int = tok.find("=")
        if eq <= 0:
            pkg_err(path, line_no, 1, "invalid pkg field '" + tok + "'")
        key: str = tok[0:eq]
        val: str = tok[eq + 1:len(tok)]
        if key == "path":
            lp.kind = "path"
            lp.path = val
        elif key == "git":
            lp.kind = "git"
            lp.url = val
        elif key == "tag":
            lp.selector_kind = "tag"
            lp.selector = val
        elif key == "rev":
            lp.selector_kind = "rev"
            lp.selector = val
        elif key == "commit":
            lp.commit = val
        elif key == "tree":
            lp.tree = val
        else:
            pkg_err(path, line_no, 1, "unknown pkg field '" + key + "'")
    if lp.kind == "path":
        if lp.path == "":
            pkg_err(path, line_no, 1, "pkg '" + lp.name + "' is missing path")
        if pkg_is_abs_path(lp.path):
            pkg_err(path, line_no, 1, "pyadamas.lock: path must be a relative path: " + lp.path)
    elif lp.kind == "git":
        if lp.url == "":
            pkg_err(path, line_no, 1, "pkg '" + lp.name + "' is missing git url")
        if pkg_is_abs_path(lp.url):
            pkg_err(path, line_no, 1, "pyadamas.lock: git url must be a relative path or remote URL: " + lp.url)
        if lp.selector_kind == "":
            pkg_err(path, line_no, 1, "pkg '" + lp.name + "' is missing tag/rev")
        if not pkg_valid_commit(lp.commit):
            pkg_err(path, line_no, 1, "pkg '" + lp.name + "' has invalid commit")
    else:
        pkg_err(path, line_no, 1, "pkg '" + lp.name + "' needs path or git")
    if not pkg_valid_tree(lp.tree):
        pkg_err(path, line_no, 1, "pkg '" + lp.name + "' has invalid tree hash")
    return lp


def pkg_parse_lock(path: str) -> PkgLock:
    lk: PkgLock = PkgLock()
    txt: str = read_source(path)
    lk.text = txt
    lines: list[str] = txt.split(CLI_NL)
    i: int = 0
    while i < len(lines):
        line_no: int = i + 1
        raw: str = lines[i]
        i += 1
        t: str = pkg_trim(raw)
        if t == "" or t[0:1] == "#":
            continue
        toks: list[str] = pkg_split_tokens(path, line_no, raw)
        if len(toks) == 0:
            continue
        head: str = toks[0]
        if head == "lock":
            continue
        if head == "root":
            if len(toks) != 3:
                pkg_err(path, line_no, 1, "invalid root line")
            lk.root_name = toks[1]
            lk.root_version = toks[2]
            continue
        if head == "pkg":
            lp: PkgLockPkg = pkg_parse_lock_pkg(path, line_no, toks)
            if lp.name in lk.pkgs:
                pkg_err(path, line_no, 1, "duplicate package '" + lp.name + "' in lock")
            lk.pkgs[lp.name] = lp
            continue
        if head == "map":
            if len(toks) < 4:
                pkg_err(path, line_no, 1, "invalid map line")
            rel: str = toks[3]
            if pkg_is_abs_path(rel):
                pkg_err(path, line_no, 1, "pyadamas.lock: path must be a relative path: " + rel)
            continue
        if head == "dep":
            if len(toks) < 4:
                pkg_err(path, line_no, 1, "invalid dep line")
            j: int = 3
            while j < len(toks):
                tok: str = toks[j]
                j += 1
                eq: int = tok.find("=")
                if eq > 0:
                    key: str = tok[0:eq]
                    val: str = tok[eq + 1:len(tok)]
                    if (key == "path" or key == "git") and pkg_is_abs_path(val):
                        pkg_err(path, line_no, 1, "pyadamas.lock: path must be a relative path: " + val)
            continue
        pkg_err(path, line_no, 1, "unknown lock line '" + head + "'")
    return lk


def pkg_render_lock(root: PkgManifest, entries: dict[str, PkgEntry], entry_order: list[str],
                    edges: list[PkgEdge], providers: dict[str, str],
                    provider_order: list[str], map_rels: dict[str, str]) -> str:
    names: list[str] = entry_order[:]
    names.sort()
    pkglines: list[str] = []
    i: int = 0
    while i < len(names):
        e: PkgEntry = entries[names[i]]
        i += 1
        if e.kind == "root":
            continue
        if e.kind == "path":
            pkglines.append("pkg " + e.name + "@" + e.version + " path=" + pkg_q(e.path) + " tree=" + e.tree)
        else:
            pkglines.append("pkg " + e.name + "@" + e.version + " git=" + pkg_q(e.url) + " " +
                            e.selector_kind + "=" + pkg_q(e.selector) + " commit=" + e.commit +
                            " tree=" + e.tree)
    ekeys: list[str] = []
    i = 0
    while i < len(edges):
        ekeys.append(edges[i].frm + "\0" + edges[i].to)
        i += 1
    ekeys.sort()
    deplines: list[str] = []
    i = 0
    while i < len(ekeys):
        key: str = ekeys[i]
        i += 1
        sep: int = key.find("\0")
        frm: str = key[0:sep]
        to: str = key[sep + 1:len(key)]
        ed: PkgEdge = pkg_find_edge(edges, frm, to)
        if ed.dep.kind == "path":
            deplines.append("dep " + frm + " " + to + " path=" + pkg_q(ed.dep.path))
        else:
            deplines.append("dep " + frm + " " + to + " git=" + pkg_q(ed.dep.url) + " " +
                            ed.dep.selector_kind + "=" + pkg_q(ed.dep.selector))
    mnames: list[str] = provider_order[:]
    mnames.sort()
    maplines: list[str] = []
    i = 0
    while i < len(mnames):
        logical: str = mnames[i]
        i += 1
        maplines.append("map " + logical + " " + providers[logical] + " " + pkg_q(map_rels[logical]))
    out: str = PKG_LOCK_HEADER + CLI_NL + "lock 1" + CLI_NL
    out += "root " + root.name + " " + root.version + CLI_NL
    if len(pkglines) > 0:
        out += CLI_NL + CLI_NL.join(pkglines) + CLI_NL
    if len(maplines) > 0:
        out += CLI_NL + CLI_NL.join(maplines) + CLI_NL
    if len(deplines) > 0:
        out += CLI_NL + CLI_NL.join(deplines) + CLI_NL
    return out


def pkg_find_edge(edges: list[PkgEdge], frm: str, to: str) -> PkgEdge:
    i: int = 0
    while i < len(edges):
        if edges[i].frm == frm and edges[i].to == to:
            return edges[i]
        i += 1
    return PkgEdge(frm, to, PkgDep(to, "", "", "", "", ""))


def pkg_write_lock_diff(expected: str, actual: str) -> None:
    exp: list[str] = expected.split(CLI_NL)
    act: list[str] = actual.split(CLI_NL)
    count: int = 0
    i: int = 0
    while i < len(exp) and count < 40:
        ln: str = exp[i]
        i += 1
        if ln == "":
            continue
        if not pkg_line_in(act, ln):
            sys.stderr.write("  + " + ln + CLI_NL)
            count += 1
    i = 0
    while i < len(act) and count < 40:
        ln = act[i]
        i += 1
        if ln == "":
            continue
        if not pkg_line_in(exp, ln):
            sys.stderr.write("  - " + ln + CLI_NL)
            count += 1


def pkg_line_in(lines: list[str], target: str) -> bool:
    i: int = 0
    while i < len(lines):
        if lines[i] == target:
            return True
        i += 1
    return False



class PkgResolver:
    def __init__(self, root_dir: str, root_manifest: PkgManifest, lock: PkgLock,
                 strict: int, offline: int) -> None:
        self.root_dir: str = root_dir
        self.root_manifest: PkgManifest = root_manifest
        self.lock: PkgLock = lock
        self.strict: int = strict
        self.offline: int = offline
        self.entries: dict[str, PkgEntry] = {}
        self.entry_order: list[str] = []
        self.edges: list[PkgEdge] = []
        self.state: dict[str, int] = {}
        self.stack: list[str] = []
        self.providers: dict[str, str] = {}
        self.provider_order: list[str] = []
        self.map_rels: dict[str, str] = {}
        self.map_abs: dict[str, str] = {}

    def pkg_resolve_all(self) -> None:
        e: PkgEntry = PkgEntry()
        e.name = self.root_manifest.name
        e.version = self.root_manifest.version
        e.kind = "root"
        e.dir = self.root_dir
        e.manifest = self.root_manifest
        self.entries[e.name] = e
        self.entry_order.append(e.name)
        self.pkg_visit(e)

    def pkg_visit(self, e: PkgEntry) -> None:
        self.state[e.name] = 1
        self.stack.append(e.name)
        names: list[str] = e.manifest.dep_order[:]
        names.sort()
        i: int = 0
        while i < len(names):
            dn: str = names[i]
            i += 1
            dep: PkgDep = e.manifest.deps[dn]
            st: int = self.state.get(dn, 0)
            if st == 1:
                self.pkg_cycle_error(dn)
            cand: PkgEntry = self.pkg_resolve_dep(e, dep)
            if dn in self.entries:
                ex: PkgEntry = self.entries[dn]
                if not pkg_entry_same(ex, cand):
                    raise ValueError("conflicting definitions for package '" + dn + "'")
                self.pkg_add_edge(e.name, dn, dep)
                if st == 0:
                    self.pkg_visit(ex)
            else:
                self.entries[dn] = cand
                self.entry_order.append(dn)
                self.pkg_add_edge(e.name, dn, dep)
                self.pkg_visit(cand)
        self.stack.pop()
        self.state[e.name] = 2

    def pkg_cycle_error(self, dn: str) -> None:
        idx: int = 0
        while idx < len(self.stack) and self.stack[idx] != dn:
            idx += 1
        msg: str = "dependency cycle: "
        j: int = idx
        while j < len(self.stack):
            if j > idx:
                msg += " -> "
            msg += self.stack[j]
            j += 1
        msg += " -> " + dn
        raise ValueError(msg)

    def pkg_add_edge(self, frm: str, to: str, dep: PkgDep) -> None:
        self.edges.append(PkgEdge(frm, to, dep))

    def pkg_resolve_dep(self, parent: PkgEntry, dep: PkgDep) -> PkgEntry:
        if dep.kind == "path":
            return self.pkg_resolve_path(parent, dep)
        return self.pkg_resolve_git(parent, dep)

    def pkg_resolve_path(self, parent: PkgEntry, dep: PkgDep) -> PkgEntry:
        actual: str = os.path.realpath(pkg_join(parent.dir, dep.path))
        if not os.path.exists(actual):
            raise ValueError("path dependency '" + dep.name + "' does not exist: " + dep.path +
                             " (P0 dependencies must be directories)")
        if not os.path.isdir(actual):
            raise ValueError("path dependency '" + dep.name + "' is not a directory: " + dep.path +
                             " (P0 dependencies must be directories)")
        mp: str = pkg_join(actual, PKG_MANIFEST_NAME)
        if not os.path.isfile(mp):
            raise ValueError("path dependency '" + dep.name + "' at '" + dep.path + "' has no pyadamas.toml")
        m: PkgManifest = pkg_parse_manifest(mp)
        if m.name != dep.name:
            raise ValueError("path dependency '" + dep.name + "' has package name '" + m.name + "' in " + mp)
        rel: str = pkg_rel_to_root(actual, self.root_dir)
        if rel == "":
            raise ValueError("path dependency '" + dep.name + "' resolves to the root package")
        tree: str = pkg_tree_hash(actual)
        e: PkgEntry = PkgEntry()
        e.name = m.name
        e.version = m.version
        e.kind = "path"
        e.path = rel
        e.tree = tree
        e.dir = actual
        e.manifest = m
        return e

    def pkg_resolve_git(self, parent: PkgEntry, dep: PkgDep) -> PkgEntry:
        actual_url: str = pkg_git_actual_url(parent.dir, dep.url)
        commit: str = ""
        tree: str = ""
        cache_dir: str = ""
        if self.strict == 1:
            if dep.name not in self.lock.pkgs:
                raise ValueError("pyadamas.lock is out of date: git dependency '" + dep.name +
                                 "' is not pinned; run 'pyadamas resolve'")
            lp: PkgLockPkg = self.lock.pkgs[dep.name]
            if lp.kind != "git":
                raise ValueError("pyadamas.lock is out of date: dependency '" + dep.name +
                                 "' source kind changed; run 'pyadamas resolve'")
            commit = lp.commit
            tree = lp.tree
            cache_dir = pkg_store_ensure_git(actual_url, commit, tree, self.offline)
        else:
            res: tuple[str, str, str] = pkg_store_resolve_git(actual_url, dep.selector_kind, dep.selector)
            commit = res[0]
            tree = res[1]
            cache_dir = res[2]
        mp: str = pkg_join(cache_dir, PKG_MANIFEST_NAME)
        if not os.path.isfile(mp):
            raise ValueError("git dependency '" + dep.name + "' has no pyadamas.toml")
        m: PkgManifest = pkg_parse_manifest(mp)
        if m.name != dep.name:
            raise ValueError("git dependency '" + dep.name + "' has package name '" + m.name + "'")
        e: PkgEntry = PkgEntry()
        e.name = m.name
        e.version = m.version
        e.kind = "git"
        e.url = dep.url
        e.selector_kind = dep.selector_kind
        e.selector = dep.selector
        e.commit = commit
        e.tree = tree
        e.dir = cache_dir
        e.manifest = m
        return e

    def pkg_finish(self) -> None:
        names: list[str] = self.entry_order[:]
        names.sort()
        i: int = 0
        while i < len(names):
            e: PkgEntry = self.entries[names[i]]
            i += 1
            mkeys: list[str] = e.manifest.module_order[:]
            mkeys.sort()
            j: int = 0
            while j < len(mkeys):
                logical: str = mkeys[j]
                j += 1
                rel: str = e.manifest.modules[logical]
                if not pkg_valid_module_name(logical):
                    raise ValueError("invalid module name '" + logical + "' in package '" + e.name + "'")
                if pkg_is_reserved_module(logical):
                    raise ValueError("module '" + logical + "' is reserved by the standard library")
                reln: str = pkg_norm_module_rel(e.name, rel)
                full: str = pkg_join(e.dir, reln)
                if not os.path.isfile(full):
                    raise ValueError("module '" + logical + "' path '" + rel +
                                     "' was not found in package '" + e.name + "'")
                if logical in self.providers:
                    raise ValueError("module '" + logical + "' is provided by both '" +
                                     self.providers[logical] + "' and '" + e.name + "'")
                self.providers[logical] = e.name
                self.provider_order.append(logical)
                self.map_rels[logical] = reln
                self.map_abs[logical] = os.path.realpath(full)

    def pkg_render_lock(self) -> str:
        return pkg_render_lock(self.root_manifest, self.entries, self.entry_order,
                               self.edges, self.providers, self.provider_order, self.map_rels)


def pkg_entry_same(a: PkgEntry, b: PkgEntry) -> bool:
    if a.name != b.name or a.version != b.version or a.kind != b.kind:
        return False
    if a.kind == "path":
        return a.path == b.path and a.tree == b.tree
    if a.kind == "git":
        return (a.url == b.url and a.selector_kind == b.selector_kind and
                a.selector == b.selector and a.commit == b.commit and a.tree == b.tree)
    return True



def pkg_find_manifest_up(src: str) -> str:
    start: str = ""
    if src == "":
        start = os.getcwd()
    else:
        ap: str = os.path.realpath(src)
        if os.path.isdir(ap):
            start = ap
        else:
            start = os.path.dirname(ap)
    d: str = start
    hop: int = 0
    while hop < 64:
        cand: str = pkg_join(d, PKG_MANIFEST_NAME)
        if os.path.isfile(cand):
            return cand
        nd: str = os.path.dirname(d)
        if nd == d or nd == "":
            break
        d = nd
        hop += 1
    return ""


def pkg_resolve_manifest_path(target: str, manifest_opt: str) -> str:
    if manifest_opt != "":
        p: str = os.path.realpath(manifest_opt)
        if not os.path.isfile(p):
            raise ValueError("manifest not found: " + manifest_opt)
        return p
    if target == "":
        mp: str = pkg_find_manifest_up("")
        if mp == "":
            raise ValueError("no pyadamas.toml found in current directory or its parents")
        return mp
    ap: str = os.path.realpath(target)
    if os.path.isfile(ap):
        if os.path.basename(ap) == PKG_MANIFEST_NAME:
            return ap
        mp = pkg_find_manifest_up(ap)
        if mp == "":
            raise ValueError("no pyadamas.toml found for " + target)
        return mp
    if os.path.isdir(ap):
        cand: str = pkg_join(ap, PKG_MANIFEST_NAME)
        if os.path.isfile(cand):
            return cand
        raise ValueError("no pyadamas.toml in " + target)
    raise ValueError("path does not exist: " + target)


def pkg_prepare_manifest(manifest_path: str, build: BuildContext, offline: int) -> int:
    root_dir: str = os.path.dirname(os.path.realpath(manifest_path))
    lock_path: str = pkg_join(root_dir, PKG_LOCK_NAME)
    try:
        rm: PkgManifest = pkg_parse_manifest(manifest_path)
    except ValueError as e:
        cli_err(str(e))
        return 2
    if not os.path.isfile(lock_path):
        cli_err("pyadamas.lock is missing; run 'pyadamas resolve'")
        return 1
    try:
        lk: PkgLock = pkg_parse_lock(lock_path)
        res: PkgResolver = PkgResolver(root_dir, rm, lk, 1, offline)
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
    build.lower.module_map = res.map_abs
    build.pkg_stamp = pkg_sha256_hex(expected.encode())
    return 0


PKG_CLI_LOCKED: list[int] = [0]
PKG_CLI_OFFLINE: list[int] = [0]


def pkg_prepare_entry(src: str, build: BuildContext, locked: int, offline: int) -> int:
    mp: str = pkg_find_manifest_up(src)
    if mp == "":
        if locked == 1:
            cli_err("--locked needs a pyadamas.toml")
            return 2
        return 0
    return pkg_prepare_manifest(mp, build, offline)


def pkg_prepare_auto(src: str, build: BuildContext) -> int:
    if build.pkg_stamp != "":
        return 0
    return pkg_prepare_entry(src, build, PKG_CLI_LOCKED[0], PKG_CLI_OFFLINE[0])


def pkg_cli_filter(args: list[str]) -> list[str]:
    PKG_CLI_LOCKED[0] = 0
    PKG_CLI_OFFLINE[0] = 0
    if len(args) < 2:
        return args
    cmd: str = args[1]
    out: list[str] = []
    i: int = 0
    seen_src: int = 0
    tail: int = 0
    while i < len(args):
        a: str = args[i]
        if i < 2:
            out.append(a)
            i += 1
            continue
        if cmd == "run":
            if tail == 1 or seen_src == 1:
                out.append(a)
                i += 1
                continue
            if a == "--":
                tail = 1
                out.append(a)
                i += 1
                continue
            if a == "--locked":
                PKG_CLI_LOCKED[0] = 1
                i += 1
                continue
            if a == "--offline":
                PKG_CLI_OFFLINE[0] = 1
                i += 1
                continue
            if a == "--target":
                out.append(a)
                i += 1
                if i < len(args):
                    out.append(args[i])
                    i += 1
                continue
            if a.startswith("-"):
                out.append(a)
                i += 1
                continue
            seen_src = 1
            out.append(a)
            i += 1
            continue
        if a == "--locked":
            PKG_CLI_LOCKED[0] = 1
            i += 1
            continue
        if a == "--offline":
            PKG_CLI_OFFLINE[0] = 1
            i += 1
            continue
        out.append(a)
        i += 1
    return out


def cli_cmd_resolve(args: list[str], start: int) -> int:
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
            cli_err("resolve: unexpected argument '" + a + "'")
            return 2
        target = a
        i += 1
    try:
        mp: str = pkg_resolve_manifest_path(target, manifest_opt)
    except ValueError as e:
        cli_err(str(e))
        return 1
    root_dir: str = os.path.dirname(os.path.realpath(mp))
    try:
        rm: PkgManifest = pkg_parse_manifest(mp)
        res: PkgResolver = PkgResolver(root_dir, rm, PkgLock(), 0, 0)
        res.pkg_resolve_all()
        res.pkg_finish()
        text: str = res.pkg_render_lock()
    except ValueError as e:
        cli_err(str(e))
        return 1
    lock_path: str = pkg_join(root_dir, PKG_LOCK_NAME)
    tmp: str = pkg_join(root_dir, ".pyadamas.lock.tmp." + str(os.getpid()))
    f = open(tmp, "w")
    f.write(text)
    f.close()
    try:
        os.replace(tmp, lock_path)
    except OSError as e:
        cli_rm(tmp)
        cli_err("cannot write pyadamas.lock: " + str(e))
        return 1
    count: int = len(res.entry_order) - 1
    if count < 0:
        count = 0
    sys.stdout.write("wrote " + lock_path + " (" + str(count) + " packages)" + CLI_NL)
    return 0
