#!/usr/bin/env bash
# Release a native binary, its matching runtime and the standard library.
set -euo pipefail
cd "$(dirname "$0")/.."
build=${1:-build/native-release}
[[ $# -le 1 ]] || { echo "usage: $0 [native-build-directory]" >&2; exit 2; }
test -f "$build/bootstrap/build.json" || { echo "Expected a native CMake build" >&2; exit 2; }
version=$("$build/pyadamas" --version)
version=${version#pyadamas }
[[ $version =~ ^[0-9]+([.][0-9]+)+$ ]] || { echo "Invalid compiler version" >&2; exit 2; }
name=pyadamas-$version-linux-x86_64
mkdir -p "${PYADAMAS_DIST:-dist}"
out=$(cd "${PYADAMAS_DIST:-dist}" && pwd)
python3 - "$build" "$name" "$out" <<'PY'
import hashlib, json, os, pathlib, subprocess, sys, tarfile, tempfile
from pathlib import Path
sys.path.insert(0, "tools")
import repro_archive
build, name, dest = Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3])
info = json.loads((build / "bootstrap/build.json").read_bytes())
if hashlib.sha256((build/"pyadamas").read_bytes()).hexdigest() != info["binary_sha256"]:
    raise SystemExit("compiler does not match native build manifest")
with tempfile.TemporaryDirectory() as temp:
    tmp = Path(temp)
    staged = tmp / "pack" / name
    subprocess.run(["cmake", "--install", build, "--prefix", staged], check=True, stdout=subprocess.DEVNULL)
    archive = tmp / (name + ".tar.gz")
    items = [(staged, name)]
    for file in ("README.md", "LICENSE", "NOTICE"):
        items.append((Path(file), f"{name}/{file}"))
    items.append((build / "bootstrap/build.json", f"{name}/manifest.json"))
    # Deterministic archive: fixed member order, mtime, uid/gid and modes.
    epoch = repro_archive.release_epoch()
    repro_archive.write_tar_gz(archive, items, epoch)
    with tarfile.open(archive, "r:gz") as stream:
        stream.extractall(tmp, filter="data")
    driver = tmp / name / "bin/pyadamas"
    src = tmp / "example.py"
    src.write_text("import math\nimport calendar\nfrom urllib.parse import quote\nprint(math.sqrt(81.0))\nprint(calendar.timegm((1970,1,1,0,0,0)))\nprint(quote(\"a b\"))\n")
    env = {k:v for k,v in os.environ.items() if not k.startswith(("PYADAMAS_", "BOOTSTRAP_"))}
    for level in ["-O0", "-O2"]:
        result = subprocess.check_output([driver, "run", level, src], cwd=tmp, env=env)
        if result != b"9.0\n0\na%20b\n":
            raise SystemExit(f"release smoke failed: {result!r}")
    import shutil
    shutil.copyfile(archive, dest / archive.name)
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    (dest / (archive.name + ".sha256")).write_text(f"{digest}  {archive.name}\n")
    print(digest, dest / archive.name)
PY
