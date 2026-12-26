# Standard Library

PyAdamas ships a subset of the Python standard library plus native modules
declared by `.pysig` signatures and backed by C runtime code.

## Layout

```text
stdlib/
  *.py                 pure PyAdamas modules
  sigs/*.pysig         declarative signatures for native modules
  *.c                  C glue for zlib/gzip, curl, shutil, tempfile
  *.cpya               C bindings consumed through `cimport`
  collections/         collections.abc host package
  urllib/              urllib.request / urllib.error / urllib.parse
```

Native modules are declared in `stdlib/sigs/` and implemented in `runtime/`:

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

## Pure PyAdamas modules

The bundled `.py` modules include:

- **Text and data**: `string`, `textwrap`, `re` (native), `difflib`, `pprint`,
  `struct`, `base64`, `binascii`, `codecs`, `csv`, `configparser`, `argparse`,
  `shlex`, `fnmatch`, `glob`.
- **Math and numbers**: `decimal`, `fractions`, `statistics`, `linalg` (native
  CBLAS), `bisect`, `heapq`, `random` (native).
- **Time and dates**: `calendar`, `datetime` (native), `time` (native).
- **Files and archives**: `io`, `tempfile`, `shutil`, `tarfile`, `zipfile`,
  `gzip`, `zlib`, `os` (native), `pathlib` (native).
- **Concurrency**: `threading` (cooperative, M=1 model), `queue`, `secrets`,
  `hmac`, `hashlib`, `uuid`.
- **Language support**: `typing`, `dataclasses`, `contextlib`, `functools`,
  `itertools`, `enum`, `abc`, `copy`, `weakref`, `traceback`, `logging`,
  `platform`, `errno`, `stat`, `__future__`, `getpass`.
- **Web**: `urllib.parse`, `urllib.request`, `urllib.error`.

## Native and C-backed modules

- `net` provides socket primitives compatible with the `go` concurrency
  primitives; see the [network library design](../design/net.md).
- `zlib` and `gzip` use the system zlib through `stdlib/gzip_glue.c`;
  `zipfile` reuses the same glue.
- `shutil` and `tempfile` use `stdlib/shutil_glue.c` and
  `stdlib/tempfile_glue.c` for `stat`/`utime`/`symlink` and exclusive-create
  primitives.
- `urllib.request` uses `stdlib/curl_glue.c` and `stdlib/_curlc.cpya` and
  requires libcurl headers/libraries at link time.
- `linalg` uses `cimport cblas` and requires a BLAS/OpenBLAS library.

If a native dependency is missing, programs using that module fail at link
time with a clear error; other modules remain usable.

## Semantics and limitations

- The library is a curated subset, not a byte-for-byte clone of CPython's
  standard library. Check each module's docstring for supported APIs and known
  differences; [CPython compatibility](../reference/compatibility.md) lists the
  main behavioral differences.
- `threading` implements cooperative virtual threads in the M=1 model, not OS
  threads; blocking waits use cooperative polling. See
  [virtual threads](../design/vthread.md).
- `weakref` is implemented with a side table that does not change the RC header
  layout; see [weak references](../design/weakref.md).
- Pure modules follow the language's static typing rules; some APIs accept
  `object`/`unknown` where CPython accepts arbitrary values, and perform runtime
  checks at the boundary.

## Adding or modifying a module

- Pure modules are regular `.py` files under `stdlib/`; docstrings are the public
  API documentation.
- Native modules declare signatures in `stdlib/sigs/*.pysig` and implement
  runtime symbols in `runtime/rt_*.c`; C bindings live in `stdlib/*.c` and
  `stdlib/*.cpya`.
- Keep API contracts, error behavior, and documented limitations precise.
