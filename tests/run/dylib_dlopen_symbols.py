# dylib: dlopen dynamic library + symbol lookup via handle and direct call (shares dlsym backend with from c import).
# Test library tests/dylib/probe.c is compiled on the fly by this case (build notes at its header).
import subprocess
import sys
import dylib

so = sys.argv[0] + ".so"
r = subprocess.run(["cc", "-shared", "-fPIC", "-O2", "tests/dylib/probe.c", "-o", so],
                   capture_output=True, text=True)
print(r.returncode)

lib = dylib.load(so)
print(lib.probe_add(2, 3))
print(lib.probe_scale(4.0))
# mixed int/str signature: n + strlen(s)
print(lib.probe_mix(10, "hello"))
# char* return: inferred int by default, str annotation sets ABI
s: str = lib.probe_greet("hi")
print(s)
# multiple symbols from the same handle
print(lib.probe_add(40, 2))
print(dylib.close(lib))
# --- expect ---
# 0
# 5
# 10.0
# 15
# hi
# 42
# 0
