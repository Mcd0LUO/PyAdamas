#!/usr/bin/env python3
"""Shared native Windows link acceleration layer (calls rust-lld / ld directly, skipping the gcc driver and glue recompiles).

Design principles:
- Only a link acceleration wrapper; falls back to gcc on unknown args, missing libs, or no rust-lld/ld.
- Content-hash cache for fastcc.exe and precompiled stdlib/*_glue.o, reused across lanes and runs on the same toolchain.
- Does not change compiler semantics or test isolation; callers inject via env vars `PYADAMAS_CC` /
  `PYADAMAS_WIN64_AS`, or generate env patches via `fastcc_env()`.
"""
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import threading

ROOT = Path(__file__).resolve().parents[1]

_PREPARE_LOCK = threading.Lock()
_PREPARED_CACHE: dict[str, str | None] = {}

FAST_CC_SOURCE = r"""
#include <process.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static const char *prefix[] = { %s };
static const char *suffix[] = { %s };
static const char *map_from[] = { %s };
static const char *map_to[] = { %s };
#define NP (int)(sizeof(prefix)/sizeof(prefix[0]))
#define NS (int)(sizeof(suffix)/sizeof(suffix[0]))
#define NM (int)(sizeof(map_from)/sizeof(map_from[0]))

static char norm_ch(char c) {
    if (c == '\\') return '/';
    if (c >= 'A' && c <= 'Z') return (char)(c + ('a' - 'A'));
    return c;
}

static int same_path(const char *a, const char *b) {
    while (*a && *b) {
        if (norm_ch(*a) != norm_ch(*b)) return 0;
        a++; b++;
    }
    return *a == 0 && *b == 0;
}

static const char *mapped(const char *a) {
    for (int i = 0; i < NM; i++) {
        if (same_path(a, map_from[i])) return map_to[i];
    }
    return NULL;
}

int main(int argc, char **argv) {
    int fallback = 0;
    for (int i = 1; i < argc; i++) {
        char *a = argv[i];
        if (strcmp(a, "-c") == 0) { fallback = 1; break; }
        size_t n = strlen(a);
        if (n >= 2 && strcmp(a + n - 2, ".c") == 0) {
            if (!mapped(a)) { fallback = 1; break; }
            continue;
        }
        if (a[0] == '-') {
            if (strcmp(a, "-o") == 0 || strcmp(a, "-u") == 0 || strcmp(a, "-l") == 0) { i++; continue; }
            if (strncmp(a, "-Wl,--stack,", 12) == 0) continue;
            if (strncmp(a, "-Wl,", 4) == 0) { fallback = 1; break; }
            continue;
        }
        if (n >= 2 && (strcmp(a + n - 2, ".o") == 0 || strcmp(a + n - 2, ".a") == 0)) continue;
        fallback = 1; break;
    }
    if (fallback) {
        char **ga = (char **)malloc(sizeof(char *) * (argc + 2));
        if (!ga) return 127;
        ga[0] = "gcc";
        for (int i = 1; i < argc; i++) ga[i] = argv[i];
        ga[argc] = NULL;
        return (int)_spawnvp(_P_WAIT, "gcc", (const char * const *)ga);
    }
    const char *out = NULL;
    for (int i = 1; i < argc; i++) {
        if (strcmp(argv[i], "-o") == 0 && i + 1 < argc) { out = argv[i + 1]; break; }
        if (strncmp(argv[i], "-o", 2) == 0 && argv[i][2]) { out = argv[i] + 2; break; }
    }
    if (!out) return 2;
    char **la = (char **)malloc(sizeof(char *) * (argc + NP + NS + 8));
    if (!la) return 127;
    int k = 0;
    la[k++] = "ld";
    for (int i = 0; i < NP; i++) la[k++] = (char *)prefix[i];
    la[k++] = "-o"; la[k++] = (char *)out;
    for (int i = 1; i < argc; i++) {
        char *a = argv[i];
        if (strcmp(a, "-o") == 0) { i++; continue; }
        if (strncmp(a, "-o", 2) == 0 && a[2]) continue;
        if (strcmp(a, "-u") == 0 && i + 1 < argc) { la[k++] = a; la[k++] = argv[++i]; continue; }
        if (strcmp(a, "-l") == 0 && i + 1 < argc) { la[k++] = argv[++i]; continue; }
        if (strncmp(a, "-Wl,--stack,", 12) == 0) { la[k++] = "--stack"; la[k++] = a + 12; continue; }
        if (a[0] == '-' && strncmp(a, "-l", 2) != 0) continue;
        const char *m = mapped(a);
        la[k++] = (char *)(m ? m : a);
    }
    for (int i = 0; i < NS; i++) la[k++] = (char *)suffix[i];
    la[k] = NULL;
    intptr_t rc = _spawnvp(_P_WAIT, "ld", (const char * const *)la);
    return rc < 0 ? 127 : (int)rc;
}
"""


FAST_CC_LLD_SOURCE = r"""
#include <process.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>

static const char *lld_exe = "%s";
static const char *lld_head[] = { "-flavor", "link", "/lldmingw", "/subsystem:console", "/threads:1" };
static const char *prefix[] = { %s };
static const char *suffix[] = { %s };
static const char *lib_name[] = { %s };
static const char *lib_path[] = { %s };
static const char *map_from[] = { %s };
static const char *map_to[] = { %s };
#define NP (int)(sizeof(prefix)/sizeof(prefix[0]))
#define NS (int)(sizeof(suffix)/sizeof(suffix[0]))
#define NL (int)(sizeof(lib_name)/sizeof(lib_name[0]))
#define NM (int)(sizeof(map_from)/sizeof(map_from[0]))
#define NH (int)(sizeof(lld_head)/sizeof(lld_head[0]))

static char norm_ch(char c) {
    if (c == '\\') return '/';
    if (c >= 'A' && c <= 'Z') return (char)(c + ('a' - 'A'));
    return c;
}

static int same_path(const char *a, const char *b) {
    while (*a && *b) {
        if (norm_ch(*a) != norm_ch(*b)) return 0;
        a++; b++;
    }
    return *a == 0 && *b == 0;
}

static const char *mapped(const char *a) {
    for (int i = 0; i < NM; i++) {
        if (same_path(a, map_from[i])) return map_to[i];
    }
    return NULL;
}

static const char *find_lib(const char *name) {
    for (int i = 0; i < NL; i++) {
        if (strcmp(name, lib_name[i]) == 0) return lib_path[i];
    }
    return NULL;
}

static int fallback_gcc(int argc, char **argv) {
    char **ga = (char **)malloc(sizeof(char *) * (argc + 2));
    if (!ga) return 127;
    ga[0] = "gcc";
    for (int i = 1; i < argc; i++) ga[i] = argv[i];
    ga[argc] = NULL;
    return (int)_spawnvp(_P_WAIT, "gcc", (const char * const *)ga);
}

int main(int argc, char **argv) {
    int fallback = 0;
    for (int i = 1; i < argc && !fallback; i++) {
        char *a = argv[i];
        if (strcmp(a, "-c") == 0) { fallback = 1; break; }
        size_t n = strlen(a);
        if (n >= 2 && strcmp(a + n - 2, ".c") == 0) {
            if (!mapped(a)) fallback = 1;
            continue;
        }
        if (a[0] == '-') {
            if (strcmp(a, "-o") == 0 || strcmp(a, "-u") == 0) { i++; continue; }
            if (strcmp(a, "-l") == 0) {
                if (i + 1 >= argc || !find_lib(argv[i + 1])) { fallback = 1; break; }
                i++;
                continue;
            }
            if (strncmp(a, "-l", 2) == 0) {
                if (!find_lib(a + 2)) { fallback = 1; break; }
                continue;
            }
            if (strncmp(a, "-Wl,--stack,", 12) == 0) continue;
            if (strncmp(a, "-Wl,", 4) == 0) { fallback = 1; break; }
            continue;
        }
        if (n >= 2 && (strcmp(a + n - 2, ".o") == 0 || strcmp(a + n - 2, ".a") == 0)) continue;
        fallback = 1; break;
    }
    if (fallback) return fallback_gcc(argc, argv);
    const char *out = NULL;
    for (int i = 1; i < argc; i++) {
        if (strcmp(argv[i], "-o") == 0 && i + 1 < argc) { out = argv[i + 1]; break; }
        if (strncmp(argv[i], "-o", 2) == 0 && argv[i][2]) { out = argv[i] + 2; break; }
    }
    if (!out) return 2;
    char **la = (char **)malloc(sizeof(char *) * (argc * 2 + NP + NS + NH + 16));
    if (!la) return 127;
    int k = 0;
    la[k++] = (char *)lld_exe;
    for (int i = 0; i < NH; i++) la[k++] = (char *)lld_head[i];
    char *outarg = (char *)malloc(strlen(out) + 8);
    if (!outarg) return 127;
    sprintf(outarg, "/out:%%s", out);
    la[k++] = outarg;
    for (int i = 0; i < NP; i++) la[k++] = (char *)prefix[i];
    for (int i = 1; i < argc; i++) {
        char *a = argv[i];
        if (strcmp(a, "-o") == 0) { i++; continue; }
        if (strncmp(a, "-o", 2) == 0 && a[2]) continue;
        if (strcmp(a, "-u") == 0 && i + 1 < argc) {
            char *sym = argv[++i];
            char *inc = (char *)malloc(strlen(sym) + 12);
            if (!inc) return 127;
            sprintf(inc, "/include:%%s", sym);
            la[k++] = inc;
            continue;
        }
        if (strcmp(a, "-l") == 0 && i + 1 < argc) {
            la[k++] = (char *)find_lib(argv[++i]);
            continue;
        }
        if (strncmp(a, "-l", 2) == 0) {
            la[k++] = (char *)find_lib(a + 2);
            continue;
        }
        if (strncmp(a, "-Wl,--stack,", 12) == 0) {
            char *st = (char *)malloc(strlen(a) + 4);
            if (!st) return 127;
            sprintf(st, "/stack:%%s", a + 12);
            la[k++] = st;
            continue;
        }
        if (a[0] == '-' && strncmp(a, "-l", 2) != 0) continue;
        const char *m = mapped(a);
        la[k++] = (char *)(m ? m : a);
    }
    for (int i = 0; i < NS; i++) la[k++] = (char *)suffix[i];
    la[k] = NULL;
    intptr_t rc = _spawnvp(_P_WAIT, lld_exe, (const char * const *)la);
    return rc < 0 ? 127 : (int)rc;
}
"""

_COMMON_WIN_LIBS = frozenset({
    "mingw32", "gcc", "gcc_eh", "mingwex", "msvcrt", "kernel32", "pthread",
    "advapi32", "shell32", "user32", "iconv", "ws2_32", "wsock32", "m",
    "oldnames", "stdc++", "gcc_s", "uuid", "ole32", "oleaut32", "comctl32",
    "comdlg32", "winmm", "gdi32", "gdiplus", "imm32", "uxtheme", "dwmapi",
    "iphlpapi", "secur32", "crypt32", "bcrypt", "dbghelp", "psapi", "version",
    "shlwapi", "netapi32", "wtsapi32", "rpcrt4", "mpr", "winhttp", "setupapi",
    "odbc32", "userenv", "winspool", "msimg32", "dnsapi",
    # stdlib compression and optional external deps: missing "z" makes zipfile/tarfile/gzip fall back to gcc and recompile glue C in bulk.
    "z", "bz2", "lzma", "zstd", "ffi", "gmp", "intl", "ssl", "crypto",
    "curl", "openblas",
})


def _c_strings(items: list[str]) -> str:
    return ", ".join('"' + x.replace("\\", "\\\\").replace('"', '\\"') + '"' for x in items)


def _find_rust_lld() -> str | None:
    override = os.environ.get("PYADAMAS_WIN64_LLD", "")
    if override and os.path.isfile(override):
        return override
    direct = shutil.which("rust-lld")
    if direct:
        return direct
    roots: list[str] = []
    rustc = shutil.which("rustc")
    if rustc:
        try:
            p = subprocess.run([rustc, "--print", "sysroot"], capture_output=True,
                               text=True, timeout=20)
            if p.returncode == 0 and p.stdout.strip():
                roots.append(p.stdout.strip())
        except Exception:
            pass
    rh = os.environ.get("RUSTUP_HOME", "")
    if rh:
        roots.append(rh)
    roots.append(str(Path.home() / ".rustup"))
    for root in roots:
        rootp = Path(root)
        bases = [rootp] if rootp.name == "toolchains" else [rootp / "toolchains"]
        for base in bases:
            for cand in sorted(base.glob("*/lib/rustlib/x86_64-pc-windows-gnu/bin/rust-lld.exe")):
                if cand.is_file():
                    return str(cand)
    return None


def _gcc_library_map(gcc: str) -> dict[str, str]:
    libs: dict[str, str] = {}
    try:
        p = subprocess.run([gcc, "-print-search-dirs"], capture_output=True, text=True, timeout=30)
        line = [ln for ln in p.stdout.splitlines() if ln.startswith("libraries:")][-1]
        for d in line.split("=", 1)[1].split(";"):
            dp = Path(d.strip())
            if not dp.is_dir():
                continue
            for f in sorted(dp.glob("lib*.a")):
                base = f.name[3:-2]
                if base.endswith(".dll"):
                    key = base[:-4]
                    if key not in _COMMON_WIN_LIBS or key in libs:
                        continue
                else:
                    key = base
                    if key not in _COMMON_WIN_LIBS:
                        continue
                libs[key] = str(f)
    except Exception:
        pass
    return libs


def _default_cache_root() -> Path:
    override = os.environ.get("PYADAMAS_FASTCC_CACHE", "")
    if override:
        return Path(override)
    base = Path(tempfile.gettempdir()) / "pyadamas-fastcc-cache"
    if " " not in str(base):
        return base
    return ROOT / "build" / ".fastcc-cache"


def _cache_key(gcc: str, lld: str | None, glues: list[Path]) -> str:
    h = hashlib.sha256()
    h.update(b"win-fastcc-v3\0")
    h.update(FAST_CC_LLD_SOURCE.encode("utf-8"))
    h.update(b"\0")
    h.update(FAST_CC_SOURCE.encode("utf-8"))
    h.update(b"\0")
    h.update(gcc.encode("utf-8"))
    h.update(b"\0")
    try:
        st = os.stat(gcc)
        h.update(f"{st.st_size}:{st.st_mtime_ns}".encode("ascii"))
    except OSError:
        pass
    try:
        ver = subprocess.run([gcc, "--version"], capture_output=True, text=True, timeout=20)
        h.update(ver.stdout.splitlines()[0].encode("utf-8", "replace"))
    except Exception:
        pass
    h.update(b"\0")
    if lld:
        h.update(lld.encode("utf-8"))
        try:
            st = os.stat(lld)
            h.update(f":{st.st_size}:{st.st_mtime_ns}".encode("ascii"))
        except OSError:
            pass
    for gf in glues:
        h.update(b"\0")
        h.update(str(gf).encode("utf-8"))
        h.update(b"\0")
        try:
            h.update(gf.read_bytes())
        except OSError:
            pass
    return h.hexdigest()[:20]


def fastcc_env(fast_cc: str | None) -> dict[str, str]:
    if not fast_cc:
        return {}
    return {"PYADAMAS_WIN64_AS": "as", "PYADAMAS_CC": fast_cc}


def _atomic_build_exe(exe_path: Path, src_path: Path, gcc: str, flags: list[str]) -> bool:
    tmp_exe = exe_path.parent / f".{exe_path.stem}.{os.getpid()}.tmp.exe"
    built = subprocess.run([gcc, *flags, "-o", str(tmp_exe), str(src_path)],
                           capture_output=True, timeout=120)
    if built.returncode != 0 or not tmp_exe.is_file():
        try:
            tmp_exe.unlink(missing_ok=True)
        except OSError:
            pass
        return False
    os.replace(tmp_exe, exe_path)
    return True


def _build_into(work_root: Path, gcc: str, lld: str | None, glues: list[Path]) -> str | None:
    probe = subprocess.run([gcc, "-###", "-o", "probe.exe", "probe.o"],
                           capture_output=True, text=True, timeout=30)
    line = [ln for ln in probe.stderr.splitlines() if "collect2" in ln][-1]
    toks = [a or b for a, b in re.findall(r'"([^"]*)"|(\S+)', line)]
    res = []
    i = 0
    while i < len(toks):
        if toks[i] == "-plugin":
            i += 2
            continue
        if toks[i].startswith("-plugin-opt="):
            i += 1
            continue
        res.append(toks[i])
        i += 1
    idx = res.index("probe.o")
    pre = [x for x in res[1:idx] if x not in ("-o", "probe.exe")]
    post = res[idx + 1:]
    crt2 = next(x for x in pre if "crt2." in x)
    crtbegin = next(x for x in pre if "crtbegin." in x)
    crtend = next(x for x in post if "crtend." in x)
    ldirs = [x for x in pre if x.startswith("-L")]
    libs = []
    for x in post:
        if x.startswith("-l") and x not in libs:
            libs.append(x)
    map_from: list[str] = []
    map_to: list[str] = []
    for cf in glues:
        of = work_root / ("glue_" + cf.stem + ".o")
        if not of.is_file():
            tmp_o = work_root / f".glue_{cf.stem}.{os.getpid()}.tmp.o"
            built_glue = subprocess.run([gcc, "-c", "-o", str(tmp_o), str(cf)],
                                        capture_output=True, timeout=120)
            if built_glue.returncode == 0 and tmp_o.is_file():
                os.replace(tmp_o, of)
            else:
                try:
                    tmp_o.unlink(missing_ok=True)
                except OSError:
                    pass
        if of.is_file():
            map_from.append(str(cf))
            map_to.append(str(of))
    if lld:
        libmap = _gcc_library_map(gcc)
        default_paths = []
        lld_ok = True
        for x in libs:
            lname = x[2:]
            lp = libmap.get(lname)
            if not lp:
                resolved = subprocess.run([gcc, "-print-file-name=lib" + lname + ".a"],
                                          capture_output=True, text=True, timeout=30).stdout.strip()
                if resolved and os.path.isfile(resolved):
                    libmap[lname] = lp = resolved
            if not lp:
                lld_ok = False
                break
            default_paths.append(lp)
        if lld_ok:
            names = sorted(libmap)
            paths = [libmap[n] for n in names]
            lld_literal = lld.replace("\\", "\\\\").replace('"', '\\"')
            lld_src = work_root / "fastcc_lld.c"
            exe_path = work_root / "fastcc.exe"
            lld_src.write_text(
                FAST_CC_LLD_SOURCE % (
                    lld_literal,
                    _c_strings([crt2, crtbegin]),
                    _c_strings(default_paths + [crtend]),
                    _c_strings(names),
                    _c_strings(paths),
                    _c_strings(map_from),
                    _c_strings(map_to),
                ),
                encoding="utf-8",
            )
            if _atomic_build_exe(exe_path, lld_src, gcc, ["-O0"]):
                return str(exe_path)
    prefix = [crt2, crtbegin] + ldirs
    suffix = libs + [crtend]
    src_path = work_root / "fastcc.c"
    exe_path = work_root / "fastcc.exe"
    src_path.write_text(
        FAST_CC_SOURCE % (_c_strings(prefix), _c_strings(suffix),
                          _c_strings(map_from), _c_strings(map_to)),
        encoding="utf-8",
    )
    if _atomic_build_exe(exe_path, src_path, gcc, ["-O2"]):
        return str(exe_path)
    return None


def prepare_fast_cc(work_root: Path | None = None, *, use_cache: bool = True) -> str | None:
    """Return the path of fastcc.exe that calls rust-lld / ld directly; None when unavailable or on failure (callers fall back to gcc).

    When work_root is unset and use_cache=True, the result is cached in a content-hash directory and reused across lanes and runs.
    """
    if os.name != "nt":
        return None
    if os.environ.get("PYADAMAS_NO_FASTCC") == "1":
        return None
    gcc = shutil.which("gcc")
    ld_bfd = shutil.which("ld")
    lld = _find_rust_lld()
    if not gcc or not shutil.which("as") or (not lld and not ld_bfd):
        return None
    glues = sorted((ROOT / "stdlib").glob("*_glue.c"))
    try:
        if work_root is not None and not use_cache:
            return _build_into(work_root, gcc, lld, glues)
        key = _cache_key(gcc, lld, glues)
        with _PREPARE_LOCK:
            cached = _PREPARED_CACHE.get(key)
            if cached and os.path.isfile(cached):
                return cached
            cache_dir = (work_root if work_root is not None else _default_cache_root()) / key
            cache_dir.mkdir(parents=True, exist_ok=True)
            exe = cache_dir / "fastcc.exe"
            glue_ok = all((cache_dir / ("glue_" + cf.stem + ".o")).is_file() for cf in glues)
            if exe.is_file() and glue_ok and " " not in str(exe):
                _PREPARED_CACHE[key] = str(exe)
                return str(exe)
            # With spaces in the path, fall back to no-cache or temp dir, avoiding word splitting by os.system in src/driver/win.py.
            target_dir = cache_dir
            if " " in str(target_dir):
                fallback_root = ROOT / "build" / ".fastcc-cache" / key
                fallback_root.mkdir(parents=True, exist_ok=True)
                target_dir = fallback_root
                exe = target_dir / "fastcc.exe"
                glue_ok = all((target_dir / ("glue_" + cf.stem + ".o")).is_file() for cf in glues)
                if exe.is_file() and glue_ok and " " not in str(exe):
                    _PREPARED_CACHE[key] = str(exe)
                    return str(exe)
            if " " in str(target_dir):
                return None
            res = _build_into(target_dir, gcc, lld, glues)
            if res:
                _PREPARED_CACHE[key] = res
            return res
    except Exception:
        return None
