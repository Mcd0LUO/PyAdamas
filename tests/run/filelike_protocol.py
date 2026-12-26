# FileLike passed to a file parameter must work -- **without lang_gaps**.
#
# Defect (fixed): class method "qualified name.method name -> slot" registration was entirely under
# `if (opts_.lang_gaps)`, while file protocol generalization (passing StringIO across modules to
# `f: file`) depended on that table. So:
#
#   import csv, io
#   csv.reader(io.StringIO('a,b\n1,2\n'))
#     -> pyadamas: uncaught AttributeError: object has no attribute 'read'
#
# Fix: classes with read+write method surface (FileLike) register method table unconditionally.
#
# ## This case's comments must not contain that trigger word
#
# because build-side program_wants_lang_gaps() uses **plain source text search** to decide whether
# to enable lang_gaps -- words in comments and strings match too.
#
#     # comment contains that word   -> program works (bug masked)
#     # comment does not contain it  -> program crashes
#
# This text heuristic itself causes false positives/negatives, but only "FileLike must not
# depend on it" is fixed here; heuristic tracked separately. Deliberately no trigger word here so the case catches the bug.
#
# Verified with pre-fix code: this file indeed crashed.

import csv
import io


def main() -> None:
    buf = io.StringIO('a,b\n1,2\n')
    rows = csv.reader(buf)
    print('stringio', rows)

    buf2 = io.StringIO('x\n3\n')
    rows2 = csv.reader(buf2)
    print('again', rows2)


main()

# --- expect ---
# stringio [['a', 'b'], ['1', '2']]
# again [['x'], ['3']]
