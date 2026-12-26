# native_sigs_python_syntax.py -- full coverage of declarative signatures (.pysig uses Python syntax)
#
# stdlib/sigs/*.pysig switched from custom syntax to Python syntax (Lexer/Parser +
# annotations reused by typecheck). Signature behavior must match before migration: this case calls
# all 8 time functions + 2 constants, and all 16 os.path functions, compared against CPython.
#
# Declaration mechanisms covered:
#   * convention-derived runtime symbols (pa_time_sleep / pa_os_path_join)
#   * optional params with defaults (localtime/gmtime -1e300 sentinel = current time)
#   * variadic args (strftime *args: unknown, join *parts: str)
#   * tuple[int, ...] / tuple[str, str] return types
#   * annotated constants (CLOCK_REALTIME / CLOCK_MONOTONIC)
#   * from-import native name resolution (native_fn uses declaration table)

import os
import os.path as osp
from pathlib import Path
import shutil
import tempfile
import time
from os.path import (abspath, basename, dirname, exists, expanduser, getsize,
                     getmtime, isdir, isfile, islink, join, normpath, realpath,
                     samefile, split, splitext)
from time import (gmtime, localtime, mktime, monotonic, perf_counter, sleep,
                  strftime, time)

# -- time: 8 functions + 2 constants --
print("time_positive", time() > 0)
t0 = monotonic()
sleep(0.005)
print("monotonic_advances", monotonic() >= t0)
print("perf_positive", perf_counter() > 0)
print("gmtime_epoch", gmtime(0)[:6] == (1970, 1, 1, 0, 0, 0))
print("localtime_len", len(localtime(0)) == 9)
print("strftime", strftime("%Y-%m-%d", (2000, 1, 2, 3, 4, 5, 0, 0, 0)))
print("mktime_positive", mktime((2000, 1, 1, 0, 0, 0, 0, 0, 0)) > 0)
print("clock_consts", time.CLOCK_REALTIME, time.CLOCK_MONOTONIC)

# -- os.path: 16 functions --
print("join", join("a", "b", "c").replace("\\", "/"))
print("basename", basename("/x/y/z.txt"))
print("dirname", dirname("/x/y/z.txt"))
print("splitext", splitext("a/b.tar.gz"))
print("split", split("/x/y/z.txt"))
print("normpath", normpath("/a//b/../c"))
_td = tempfile.mkdtemp(prefix="pa524_")
_td2 = tempfile.mkdtemp(prefix="pa524b_")
_tf = join(_td, "f.txt")
_fw = open(_tf, "w")
_fw.write("host")
_fw.close()
print("abspath_abs", abspath(_td) == realpath(_td))
print("expanduser_home", Path(expanduser("~")).is_absolute())
print("realpath_tmp", realpath(_td) == abspath(_td))
print("exists", exists(_td), isdir(_td), isfile(_tf))
print("missing", exists(join(_td, "nonexistent-pyadamas-xyz")), islink(join(_td, "nonexistent-pyadamas-xyz")))
print("getsize_positive", getsize(_tf) > 0)
print("getmtime_positive", getmtime(_tf) > 0)
print("samefile", samefile(_td, _td), samefile(_td, _td2))
print("osp_alias", osp.basename("/q/w"), osp.isdir(_td))
shutil.rmtree(_td, ignore_errors=True)
shutil.rmtree(_td2, ignore_errors=True)

# --- expect ---
# time_positive True
# monotonic_advances True
# perf_positive True
# gmtime_epoch True
# localtime_len True
# strftime 2000-01-02
# mktime_positive True
# clock_consts 0 1
# join a/b/c
# basename z.txt
# dirname /x/y
# splitext ('a/b.tar', '.gz')
# split ('/x/y', 'z.txt')
# normpath /a/c
# abspath_abs True
# expanduser_home True
# realpath_tmp True
# exists True True True
# missing False False
# getsize_positive True
# getmtime_positive True
# samefile True False
# osp_alias w True
