#!/usr/bin/env python3
"""Package a native Windows release (zip + sha256) with unpack smoke checks."""
import hashlib
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile


def sha256(path: pathlib.Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> int:
    root = pathlib.Path(__file__).resolve().parent.parent
    build = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else "build/win")
    if not build.is_absolute():
        build = root / build
    manifest = build / "bootstrap/build.json"
    exe = build / "pyadamas.exe"
    if not manifest.is_file() or not exe.is_file():
        sys.stderr.write("Expected a native Windows CMake build\n")
        return 2
    info = json.loads(manifest.read_bytes())
    if sha256(exe) != info.get("binary_sha256"):
        sys.stderr.write("compiler does not match native build manifest\n")
        return 2
    version = subprocess.check_output([str(exe), "--version"], text=True).strip()
    version = version[len("pyadamas "):] if version.startswith("pyadamas ") else version
    if not re.fullmatch(r"[0-9]+([.][0-9]+)+", version):
        sys.stderr.write("Invalid compiler version\n")
        return 2
    name = f"pyadamas-{version}-windows-x86_64"
    dest = pathlib.Path(os.environ.get("PYADAMAS_DIST", "dist"))
    if not dest.is_absolute():
        dest = root / dest
    dest.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as temp:
        tmp = pathlib.Path(temp)
        staged = tmp / "pack" / name
        subprocess.run(
            ["cmake", "--install", str(build), "--prefix", str(staged)],
            check=True,
            stdout=subprocess.DEVNULL,
        )
        archive = tmp / (name + ".zip")
        items = [(file, f"{name}/{file.relative_to(staged).as_posix()}")
                 for file in sorted(staged.rglob("*")) if file.is_file()]
        for extra in ("README.md", "LICENSE", "NOTICE"):
            src = root / extra
            if src.is_file():
                items.append((src, f"{name}/{extra}"))
        items.append((manifest, f"{name}/manifest.json"))
        # Deterministic archive: fixed member order, timestamps and modes.
        sys.path.insert(0, str(root / "tools"))
        import repro_archive
        repro_archive.write_zip(archive, items, repro_archive.release_epoch())
        with zipfile.ZipFile(archive) as stream:
            stream.extractall(tmp)
        driver = tmp / name / "bin/pyadamas.exe"
        if not driver.is_file():
            sys.stderr.write("release archive is missing bin/pyadamas.exe\n")
            return 1
        src = tmp / "example.py"
        src.write_text("import math\nimport calendar\nfrom urllib.parse import quote\nprint(math.sqrt(81.0))\nprint(calendar.timegm((1970,1,1,0,0,0)))\nprint(quote(\"a b\"))\n", encoding="utf-8")
        env = {
            k: v
            for k, v in os.environ.items()
            if not k.startswith(("PYADAMAS_", "BOOTSTRAP_"))
        }
        for level in ("-O0", "-O2"):
            result = subprocess.check_output(
                [str(driver), "run", level, str(src)],
                cwd=tmp,
                env=env,
                stderr=subprocess.DEVNULL,
                timeout=180,
            )
            if result != b"9.0\n0\na%20b\n":
                sys.stderr.write(f"release smoke failed: {result!r}\n")
                return 1
        out = dest / archive.name
        shutil.copyfile(archive, out)
        digest = sha256(out)
        (dest / (out.name + ".sha256")).write_text(f"{digest}  {out.name}\n", encoding="utf-8")
        print(digest, out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
