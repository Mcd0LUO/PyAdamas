# fnmatch()/filter() use platform normcase (Windows: lower + '\'), fnmatchcase() stays exact.
import fnmatch
import os

win = os.name == "nt"
print("case", fnmatch.fnmatch("A.TXT", "*.txt") == win)
print("slash", fnmatch.fnmatch("a/b.txt", "a\\b.txt") == win)
print("case_exact", fnmatch.fnmatchcase("A.TXT", "*.txt"))
print("filter_case", len(fnmatch.filter(["A.TXT", "x.txt"], "*.txt")) == (2 if win else 1))
print("filter_slash", len(fnmatch.filter(["a/b.txt"], "a\\b.txt")) == (1 if win else 0))

# --- expect ---
# case True
# slash True
# case_exact False
# filter_case True
# filter_slash True
