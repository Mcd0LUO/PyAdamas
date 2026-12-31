# Path.write_text honors encoding/errors keywords and positional arguments.
import os
import tempfile
from pathlib import Path

d = tempfile.mkdtemp()
p = Path(d) / "enc.txt"
p.write_text("café\n", encoding="latin-1")
print(p.read_bytes())
print(p.read_text(encoding="latin-1").splitlines())
p.write_text("é", "latin-1", "strict")
print(p.read_bytes())
p.write_bytes(b"\xff\x00")
print(p.read_bytes())
p.unlink()
os.rmdir(d)

# --- expect ---
# b'caf\xe9\n'
# ['café']
# b'\xe9'
# b'\xff\x00'
