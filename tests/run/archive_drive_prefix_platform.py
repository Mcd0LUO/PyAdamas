# zipfile drive-prefix sanitization is Windows-only; POSIX preserves leading "C:".
import os
import shutil
import tempfile
import zipfile

d = tempfile.mkdtemp(prefix="pa_drive_")
try:
    p = d + "/t.zip"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("C:evil.txt", "ok")
    out = d + "/ex"
    with zipfile.ZipFile(p) as z:
        z.extractall(out)
    names = sorted(os.listdir(out))
    want = "evil.txt" if os.name == "nt" else "C:evil.txt"
    print(names == [want])
finally:
    shutil.rmtree(d, ignore_errors=True)

# --- expect ---
# True
