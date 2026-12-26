# Error paths for c direct calls/dylib: missing symbol, missing library, missing handle symbol
# all raise OSError with the symbol/path named in the message, never a silent null-pointer jump.
import subprocess
import sys
import dylib
from c import no_such_symbol_214_xyz

try:
    no_such_symbol_214_xyz(1)
except OSError as e:
    print(e)

try:
    lib = dylib.load("./__no_such_library_214.so")
except OSError as e:
    # dlerror text varies by platform; only check that our prefix and path appear in the message
    m = str(e)
    print("dylib.load: cannot open" in m, "__no_such_library_214.so" in m)

so = sys.argv[0] + ".so"
subprocess.run(["cc", "-shared", "-fPIC", "-O2", "tests/dylib/probe.c", "-o", so],
               capture_output=True, text=True)
lib = dylib.load(so)
try:
    lib.no_such_fn_214(1)
except OSError as e:
    print(e)
print(dylib.close(lib))
# --- expect ---
# undefined C symbol 'no_such_symbol_214_xyz' (dlsym RTLD_DEFAULT)
# True True
# undefined C symbol 'no_such_fn_214' in dylib handle
# 0
