import os
import pathlib

root = pathlib.Path("/tmp/pyadamas_pilot_path_finish")
root.mkdir(parents=True, exist_ok=True)
for e in root.iterdir():
    if e.is_dir():
        for f in e.iterdir():
            os.remove(str(f))
        os.rmdir(str(e))
    else:
        os.remove(str(e))

print(root.exists(), root.is_dir(), root.is_file())
(root / "a.txt").write_text("hello")
(root / "b.txt").write_text("world")
(root / "c.log").write_text("log")
sub = root / "sub"
sub.mkdir()
(sub / "d.txt").write_text("deep")
print((root / "a.txt").read_text(), (sub / "d.txt").read_text())
(root / "a.txt").touch()
print((root / "a.txt").is_file(), (root / "a.txt").exists())
(root / "bin.dat").write_bytes(b"xyz")
print((root / "bin.dat").read_bytes())

names = []
for e in root.iterdir():
    names.append(e.name)
names.sort()
print(names)

txt = []
for e in root.glob("*.txt"):
    txt.append(e.name)
txt.sort()
print(txt)

rec = []
for e in root.rglob("*.txt"):
    rec.append(e.name)
rec.sort()
print(rec)

print(str((root / "a.txt").absolute()))
print(str((root / "a.txt").resolve()))

os.remove(str(root / "a.txt"))
os.remove(str(root / "b.txt"))
os.remove(str(root / "c.log"))
os.remove(str(root / "bin.dat"))
os.remove(str(sub / "d.txt"))
os.rmdir(str(sub))
os.rmdir(str(root))
print("done")
