# csv.DictWriter validates extrasaction at construction time.
import csv
import os
import tempfile

td = tempfile.mkdtemp(prefix="pa_csv_")
path = os.path.join(td, "out.csv")
f = open(path, "w")
try:
    w = csv.DictWriter(f, ["a"], extrasaction="ignor")
    print("bad extrasaction accepted")
except ValueError as e:
    print("csv", str(e))
f.close()
f2 = open(path, "w")
w2 = csv.DictWriter(f2, ["a"], extrasaction="ignore")
w2.writerow({"a": "1", "b": "2"})
f2.close()
f3 = open(path, "r")
print("csv_ignore", f3.read().strip())
f3.close()
os.remove(path)
os.rmdir(td)

# --- expect ---
# csv extrasaction (ignor) must be 'raise' or 'ignore'
# csv_ignore 1
