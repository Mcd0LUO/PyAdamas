"""Build independent compiler objects; cache by generated input, not mtime."""
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
from dataclasses import dataclass
import gc
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time

import objects
import units


def sha(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def write_atomic(path, text):
    with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", delete=False) as temp:
        temp.write(text)
    os.replace(temp.name, path)


def fingerprint(seed_sha, assembler, count, target="x86_64-sysv"):
    h = hashlib.sha256(f"R90-abi-v1:{target}:{seed_sha}:{count}".encode())
    for path in [assembler, Path(__file__), Path(units.__file__), Path(objects.__file__), units.JOBS_ABI]:
        h.update(bytes.fromhex(sha(path)))
    return h.digest()


@dataclass
class Build:
    root: Path
    seed: Path
    assembler: Path
    env: dict
    key: bytes
    count: int
    target: str = "x86_64-sysv"

    def compile(self, unit):
        t = time.monotonic()
        name = f"unit-{unit.index:03}"
        target = self.root / name
        target.mkdir(exist_ok=True)
        identity = json.dumps((unit.module, unit.index, unit.owned, unit.imports)).encode()
        key = hashlib.sha256(self.key + identity + unit.source).hexdigest()
        obj, meta = target / "code.o", target / "record.json"
        try:
            record = json.loads(meta.read_bytes())
            if (record["unit"] == unit.index and record["key"] == key
                    and record["layout"] and record["sha256"] == sha(obj)
                    and (target / (name + ".py")).read_bytes() == unit.source):
                return dict(record, hit=True, seconds=time.monotonic()-t)
        except (OSError, KeyError, ValueError, TypeError):
            pass  # A missing or corrupt cache record is never authoritative.
        with tempfile.TemporaryDirectory(dir=target) as stage:
            work = Path(stage)
            source = work / (name + ".py")
            source.write_bytes(unit.source)
            if b"cimport _pa_jobs as pa_jobs" in unit.source:
                shutil.copyfile(units.JOBS_ABI, work / "_pa_jobs.cpya")
            # Relative input names avoid embedding temporary paths in the ELF.
            assembly = work / "native.s"
            subprocess.run([self.seed, source.name, assembly.name, "--mode=canonical"],
                           env=self.env, cwd=work, check=True)
            compiled = time.monotonic()
            data, layout = objects.assemble_unit(assembly.read_bytes(), unit, self.count, target=self.target)
            staged = work / "code.o"
            # GAS also embeds cwd in .debug_str. Keep it stable across cache
            # misses, parallel schedules and independent build directories.
            prefix = f"--debug-prefix-map={work}=./bootstrap/objects/{name}"
            subprocess.run([self.assembler, "--64", prefix, "-o", staged], input=data,
                           cwd=work, env=self.env, check=True)
            record = dict(unit=unit.index, module=unit.module, key=key, layout=layout, sha256=sha(staged),
                          functions=len(unit.owned))
            source.replace(target / source.name)
            staged.replace(obj)
            write_atomic(meta, json.dumps(record, indent=2)+"\n")
            return dict(record, hit=False, compile_seconds=compiled-t, seconds=time.monotonic()-t)


def validate_objects(records):
    if not records or [r["unit"] for r in records] != list(range(len(records))):
        raise ValueError("missing or reordered bootstrap units")
    if len({r["layout"] for r in records}) != 1:
        raise ValueError("bootstrap class ABI differs between compilation units")


def plan(count, jobs, cache_dir=None):
    start = time.monotonic()
    # Avoid repeated full-heap scans during this short-lived planning pass.
    enabled = gc.isenabled()
    try:
        gc.disable()
        tasks, digest = units.plan(count, jobs, cache_dir=cache_dir)
    finally:
        if enabled:
            gc.enable()
    return tasks, digest, time.monotonic()-start


def generate(build, seed, seed_sha, jobs, count, env, inputs, target="x86_64-sysv"):
    tasks, digest, plan_seconds = inputs
    if target == "x86_64-win64" and os.name != "nt":
        as_name = os.getenv("PYADAMAS_WIN64_AS") or "x86_64-w64-mingw32-as"
    else:
        as_name = os.getenv("PYADAMAS_AS") or "as"
    assembler = Path(shutil.which(as_name) or as_name).resolve(strict=True)
    root = build / "bootstrap/objects"
    root.mkdir(exist_ok=True, parents=True)
    # Most of the syntax graph stays live for this short process.
    env = dict(env, CANON_IR_TEXT="0", PYADAMAS_IR_HANDOFF="1",
               PYADAMAS_GC_THRESHOLD_MB="512", PYADAMAS_TARGET=target)
    ctx = Build(root, seed, assembler, env, fingerprint(seed_sha, assembler, count, target), len(tasks), target)
    planned = time.monotonic()
    # Each adapter scans several MB of assembly. Processes also isolate the
    # seed environments and keep CPython byte processing off the global lock.
    mp_ctx = get_context("fork" if os.name != "nt" else "spawn")
    # Dispatch largest units first (LPT) so slow lower units do not form a tail straggler;
    # results are collected back in unit.index order so linked output bytes stay identical.
    ordered = sorted(tasks, key=lambda u: (-len(u.source), u.index))
    with ProcessPoolExecutor(max_workers=jobs, mp_context=mp_ctx) as pool:
        results = list(pool.map(ctx.compile, ordered))
    results.sort(key=lambda r: r["unit"])
    validate_objects(results)
    return dict(source_sha256=digest, seed_sha256=seed_sha, target=target, units=results,
                jobs=jobs, hits=sum(r["hit"] for r in results), plan_seconds=plan_seconds,
                object_seconds=time.monotonic()-planned)


# Both pinned compilers below emit RIP-relative Win64 runtime accesses.
PRE_TLS_SEEDS = {
    "fbffe0fbabeb09055434b01f91c4b48ab1d947e38fe4b8a6336985fb155ac6b6",
    "c1547a8244882d5d72b5ff5915fae8afc3ddc34e984b99ffbdcc78f5b6b76614",
}


def win64_runtime(directory, digest):
    if digest not in PRE_TLS_SEEDS:
        return directory / "rt_win64_full.a"
    seed_runtime = directory / "rt_win64_seed.a"
    if not seed_runtime.is_file():
        raise ValueError(f"pre-TLS Win64 seed requires {seed_runtime}")
    return seed_runtime


def repro_cflags():
    """Strip checkout paths from C objects so rebuilds are byte-reproducible."""
    root = Path(__file__).resolve().parent.parent
    return [f"-ffile-prefix-map={root}=.", f"-fmacro-prefix-map={root}=.",
            f"-fdebug-prefix-map={root}=."]


def link(build, record, env, cc, target="x86_64-sysv"):
    validate_objects(record["units"])
    paths = [build / "bootstrap/objects" / f"unit-{i:03}" / "code.o" for i in range(len(record["units"]))]
    for path, unit in zip(paths, record["units"]):
        if sha(path) != unit["sha256"]:
            raise ValueError(f"object changed after compilation: {path}")
    with tempfile.TemporaryDirectory(dir=build) as temp:
        if target == "x86_64-win64":
            candidate = Path(temp) / "pyadamas.exe"
            jobs_o = build / "bootstrap/pa_jobs_win.o"
            subprocess.run([cc, "-O2", "-Wall", "-Wextra", "-Werror", *repro_cflags(), "-c",
                            str(Path(__file__).resolve().parent / "pa_jobs_win.c"),
                            "-o", str(jobs_o)], env=env, check=True)
            rt_lib = win64_runtime(build, record["seed_sha256"])
            subprocess.run([cc, "-o", candidate, *paths, jobs_o, "-u", "pa_win32_init",
                            rt_lib, "-lws2_32", "-ladvapi32",
                            "-Wl,--stack,16777216,--no-insert-timestamp"], env=env, check=True)
            if os.name == "nt":
                subprocess.run([candidate, "--version"], env=env, check=True)
            else:
                assert candidate.read_bytes()[:2] == b"MZ"
            candidate.replace(build / "pyadamas.exe")
            return
        candidate = Path(temp) / "pyadamas"
        subprocess.run([cc, "-o", candidate, *paths, build / "rt.o", "-lm", "-lpthread", "-ldl",
                        "-Wl,--build-id=none"], env=env, check=True)
        subprocess.run([candidate, "--version"], env=env, check=True)
        candidate.replace(build / "pyadamas")
