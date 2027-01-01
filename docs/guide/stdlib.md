# Standard Library

PyAdamas ships a curated subset of the Python standard library alongside
compiler-builtin/native modules declared by `.pysig` signatures (or lowered
directly in the compiler) and backed by `runtime/` and `runtime/selfhost/`.

## Layout

```text
stdlib/
  *.py                 pure PyAdamas modules and native extension layers
  sigs/*.pysig         declarative signatures for native modules
  *.c                  C glue for zlib/gzip, curl, shutil, tempfile
  *.cpya               C bindings consumed through `cimport`
  collections/         collections.abc host package
  http/                http.client / http.server
  urllib/              urllib.request / urllib.error / urllib.parse
```

Native and compiler-builtin modules fall into three groups:

- **Signature-declared native modules** (`stdlib/sigs/*.pysig`, implemented in
  `runtime/` and `runtime/selfhost/`):

| Module | Signature |
|---|---|
| `collections` | `sigs/collections.pysig` |
| `datetime` | `sigs/datetime.pysig` |
| `math` | `sigs/math.pysig` |
| `net` | `sigs/net.pysig` |
| `os`, `os.path` | `sigs/os.pysig`, `sigs/os/path.pysig` |
| `pathlib` | `sigs/pathlib.pysig` |
| `random` | `sigs/random.pysig` |
| `re` | `sigs/re.pysig` |
| `sys` | `sigs/sys.pysig` |
| `time` | `sigs/time.pysig` |

- **Compiler-lowered builtin modules** (no `.pysig` file): `asyncio`, `json`,
  `operator`, `subprocess`, plus the low-level FFI modules `c` and `dylib`.
- **Hybrid native + Python extension modules**: `functools` and `itertools`
  pair a native implementation with Python additions in `stdlib/functools.py`
  and `stdlib/itertools.py` (native names take precedence; only missing names
  are exported from the extension file).

`stdlib/collections/__init__.py` exists only as a host package so
`from collections.abc import ...` resolves to `stdlib/collections/abc.py`
(whose ABCs are empty declarations for annotation resolution; `isinstance([1],
Iterable)` returns `False`).

## Bundled modules

Grouped by area (including pure `.py` modules, hybrid extensions, C-backed
wrappers, and builtin/native modules):

- **Text and data**: `string`, `textwrap`, `re` (native), `difflib`, `pprint`,
  `struct`, `base64`, `binascii`, `codecs`, `csv`, `configparser`, `tomllib`,
  `argparse`, `shlex`, `fnmatch`, `glob`, `json` (builtin).
- **Math and numbers**: `math` (native), `decimal`, `fractions`, `statistics`,
  `linalg` (native CBLAS), `bisect`, `heapq`, `random` (native).
- **Time and dates**: `calendar`, `datetime` (native), `time` (native).
- **Files, archives, and processes**: `io`, `tempfile` (C glue), `shutil`
  (C glue), `tarfile` (reuses `gzip` / `_gzipio` / `_shutilc`), `zipfile`
  (C glue via `zlib`), `gzip` (C glue via `zlib`), `zlib` (C glue), `os` /
  `os.path` (native), `pathlib` (native), `subprocess` (builtin).
- **Concurrency, networking, and crypto**: `asyncio` (builtin), `net` (native),
  `ipaddress`, `threading` (cooperative, M=1 model), `queue`, `secrets`, `hmac`,
  `hashlib`, `uuid`.
- **Language and runtime support**: `typing`, `dataclasses`, `contextlib`,
  `functools` (native + extension), `itertools` (native + extension),
  `operator` (builtin), `enum`, `abc`, `collections` (native) /
  `collections.abc`, `copy`, `weakref`, `traceback`, `logging`, `platform`,
  `errno`, `stat`, `__future__`, `getpass`, `sys` (native).
- **Web**: `http` (`http.client`, `http.server` built on `net`),
  `urllib.parse`, `urllib.request` (C glue via `_curlc`), `urllib.error`.

## Native and C-backed modules

- `net` provides socket primitives compatible with the `go` concurrency
  primitives; see the [network library design](../design/net.md).
- `zlib` and `gzip` use the system zlib through `stdlib/gzip_glue.c` and
  `stdlib/zlib.cpya`; `zipfile` reuses the same glue, and `tarfile` reuses
  `gzip` / `_gzipio` and `stdlib/_shutilc.cpya`.
- `shutil` and `tempfile` use `stdlib/shutil_glue.c` (`_shutilc.cpya`) and
  `stdlib/tempfile_glue.c` (`_tempfilec.cpya`) for `stat`/`utime`/`readlink`/
  `symlink` and exclusive-create (`open_excl`/`mkdir_excl`) primitives.
- `urllib.request` uses `stdlib/curl_glue.c` and `stdlib/_curlc.cpya` and
  requires libcurl headers/libraries at link time.
- `linalg` uses `cimport cblas` (`stdlib/cblas.cpya`) and requires an OpenBLAS
  library.

If a native dependency is missing, programs using that module fail at link
time with a clear error; other modules remain usable.

## Semantics and limitations

- The library is a curated subset, not a byte-for-byte clone of CPython's
  standard library. Check each module's docstring for supported APIs and known
  differences; [CPython compatibility](../reference/compatibility.md) lists the
  main behavioral differences.
- `gzip.GzipFile`, `zipfile.ZipFile`, `tarfile.TarFile`, `csv.reader`, and
  `urllib.request.urlopen` read/write whole payloads in memory rather than
  streaming.
- Binary file reads (`open(..., "rb").read()`) currently return raw bytes as a
  byte-counted `str`; internal helpers such as `stdlib/_gzipio.py` and
  `stdlib/shutil.py` bridge `bytes` and `str` via `typing.cast`.
- `threading` implements cooperative virtual threads in the M=1 model, not OS
  threads; blocking waits use cooperative polling (`time.sleep`). See
  [virtual threads](../design/vthread.md).
- `weakref` is implemented with a side table that does not change the RC header
  layout; see [weak references](../design/weakref.md).
- Pure modules follow the language's static typing rules; some APIs accept
  `object`/`unknown` where CPython accepts arbitrary values, and perform runtime
  checks at the boundary.

## Adding or modifying a module

- Pure modules and native extension layers are regular `.py` files under
  `stdlib/`; docstrings are the public API documentation.
- Native modules declare signatures in `stdlib/sigs/*.pysig` and implement
  runtime symbols in `runtime/rt_*.c` or `runtime/selfhost/`; C bindings live
  in `stdlib/*.c` and `stdlib/*.cpya`.
- Keep API contracts, error behavior, and documented limitations precise.
