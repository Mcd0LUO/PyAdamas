# pysig_name_merge.py -- .pysig merges with hardcoded signatures **by name** (declaration wins, undeclared kept)
#
# Background: the pysig hook used to replace the whole module, so the 6 runtime members not expressible
# in declarations (argv/executable/standard streams/exc_info) vanished. Now merges by name:
# declared func/const override hardcoded; members not declared keep hardcoded signature and lowering mapping.
# Covers both member kinds and from-import.

import sys

# Declaration side (stdlib/sigs/sys.pysig): maxsize constant + exit function
print("maxsize", sys.maxsize)
# Hardcoded side (sys base branch in src/typecheck/builtin_sigs.cpp)
print("argv_len", len(sys.argv) >= 1)
print("executable_nonempty", sys.executable != "")
print("stdout_ok", sys.stdout is not None)
print("exc_info_none", sys.exc_info()[0] is None)

from sys import maxsize as m2
from sys import argv as av
print("from_import_declared", m2 == sys.maxsize)
print("from_import_hardcoded", len(av) == len(sys.argv))
# --- expect ---
# maxsize 9223372036854775807
# argv_len True
# executable_nonempty True
# stdout_ok True
# exc_info_none True
# from_import_declared True
# from_import_hardcoded True
