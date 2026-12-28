#!/usr/bin/env python3
"""Offline PGO for single-file x86_64 SysV O2/O3 entry programs.

Training builds instrumented code, links a private counter helper and runs the
program once.  The resulting text profile binds the source, opt level, target
and CFG; a final build consumes it only in o2_layout.py branch probabilities and
emits no probes.  PYADAMAS_LTO=1 is explicitly rejected for this first version.
"""

from pathlib import Path
import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile


SUPPORTED_TARGET = "x86_64-sysv"
MAX_PROFILE_BYTES = 4 * 1024 * 1024
MAX_COUNT = 1 << 60


def die(msg):
    raise SystemExit("pgo: " + msg)


def run(cmd, env=None):
    subprocess.run(cmd, env=env, check=True)


def run_capture(cmd, env=None):
    return subprocess.run(cmd, env=env, capture_output=True, text=True)


def parse_uint(text):
    if not text.isdigit():
        die("invalid unsigned integer: " + str(text))
    value = int(text)
    if value > MAX_COUNT:
        die("counter exceeds limit: " + str(text))
    return value


def compiler_args(compiler, source, out_s, opt):
    pipe = "pipe" if opt == 2 else "pipe3"
    return [str(compiler), str(source), str(out_s), "--mode=canonical",
            "--opt-level=" + str(opt), "--opt=" + pipe]


def source_hash(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read_fields(path):
    text = Path(path).read_text()
    lines = text.splitlines()
    if not lines or not (lines[0] == "PYADAMAS-PGO-SCHEMA 1" or lines[0] == "PYADAMAS-PGO 1"):
        die("bad metadata header: " + str(path))
    fields = {}
    blocks = []
    seen_blocks = set()
    for ln in lines[1:]:
        parts = ln.split()
        if not parts:
            die("blank metadata line: " + str(path))
        if parts[0] == "block":
            if len(parts) != 4:
                die("bad block line: " + str(path))
            fidx = parse_uint(parts[1])
            bi = parse_uint(parts[2])
            value = parse_uint(parts[3])
            key = (fidx, bi)
            if key in seen_blocks:
                die("duplicate metadata block: " + str(path))
            seen_blocks.add(key)
            blocks.append((fidx, bi, value))
        elif len(parts) == 2:
            if parts[0] not in ("source", "opt", "target", "cfg", "blocks"):
                die("unknown metadata field: " + str(path))
            if parts[0] in fields:
                die("duplicate metadata field: " + str(path))
            fields[parts[0]] = parts[1]
        else:
            die("bad metadata line: " + str(path))
    return fields, blocks


def require_binding(confirmation, profile):
    if confirmation.get("binding") != "full":
        die("compiler did not confirm full PGO profile binding")
    for key in ("source", "opt", "target"):
        if confirmation.get(key) != profile[key]:
            die("compiler PGO " + key + " does not match profile")


def read_confirm(path):
    lines = Path(path).read_text().splitlines()
    if not lines or lines[0] != "PYADAMAS-PGO-CONFIRM 1":
        die("bad compiler PGO confirmation header")
    fields = {}
    blocks = set()
    for ln in lines[1:]:
        parts = ln.split()
        if not parts:
            die("blank compiler PGO confirmation line")
        if parts[0] == "block":
            if len(parts) != 3:
                die("bad compiler PGO confirmation block")
            key = (parse_uint(parts[1]), parse_uint(parts[2]))
            if key in blocks:
                die("duplicate compiler PGO confirmation block")
            blocks.add(key)
        elif parts[0] == "reason":
            if "reason" in fields:
                die("duplicate compiler PGO confirmation field")
            fields["reason"] = " ".join(parts[1:])
        elif len(parts) == 2:
            if parts[0] in fields:
                die("duplicate compiler PGO confirmation field")
            fields[parts[0]] = parts[1]
        else:
            die("bad compiler PGO confirmation line")
    return fields, blocks


def c_string(s):
    return json.dumps(str(s))


def make_helper(count, raw_path, c_path):
    lines = [
        "#include <stdio.h>",
        "long long pa_pgo_counts[" + str(count) + "];",
        "__attribute__((destructor)) static void pa_pgo_dump(void) {",
        "    FILE *f = fopen(" + c_string(raw_path) + ", \"w\");",
        "    if (!f) return;",
        "    long long i = 0;",
        "    while (i < " + str(count) + ") {",
        "        fprintf(f, \"%lld\\n\", pa_pgo_counts[i]);",
        "        i += 1;",
        "    }",
        "    fclose(f);",
        "}",
    ]
    Path(c_path).write_text("\n".join(lines) + "\n")


def parse_schema(path):
    fields, blocks = read_fields(path)
    for key in ("source", "opt", "target", "cfg", "blocks"):
        if key not in fields:
            die("missing schema field: " + key)
    n = parse_uint(fields["blocks"])
    if n < 0 or len(blocks) != n:
        die("schema block count mismatch")
    ids = {}
    for fidx, bi, ident in blocks:
        if ident < 0 or ident >= n or ident in ids:
            die("bad schema block id")
        ids[ident] = (fidx, bi)
    if len(ids) != n:
        die("schema block ids are not contiguous")
    return fields, ids


def train(args):
    if args.opt not in (2, 3):
        die("--opt must be 2 or 3")
    if args.target != SUPPORTED_TARGET:
        die("unsupported target: " + args.target)
    if os.environ.get("PYADAMAS_LTO") == "1":
        die("PGO cannot be combined with PYADAMAS_LTO=1")
    compiler = Path(args.compiler).resolve()
    source = Path(args.source).resolve()
    profile = Path(args.profile).resolve()
    if not compiler.is_file():
        die("compiler missing: " + str(compiler))
    if not source.is_file():
        die("source missing: " + str(source))
    rt = compiler.parent / "rt.o"
    if not rt.is_file():
        die("runtime object missing: " + str(rt))
    shash = source_hash(source)
    with tempfile.TemporaryDirectory(prefix="pa-pgo-") as td:
        work = Path(td)
        schema = work / "schema.txt"
        asm = work / "train.s"
        raw = work / "counts.txt"
        helper_c = work / "helper.c"
        helper_o = work / "helper.o"
        train_exe = Path(args.train_exe).resolve() if args.train_exe else work / "train"
        env = dict(os.environ)
        env.pop("PYADAMAS_PGO_PROFILE", None)
        env.pop("PYADAMAS_PGO_CONFIRM", None)
        env["PYADAMAS_CODEGEN_JOBS"] = "1"
        env["PYADAMAS_PGO_TRAIN"] = "1"
        env["PYADAMAS_PGO_SCHEMA"] = str(schema)
        env["PYADAMAS_PGO_SOURCE"] = shash
        env["PYADAMAS_PGO_OPT"] = str(args.opt)
        run(compiler_args(compiler, source, asm, args.opt), env=env)
        if not schema.is_file():
            die("training compiler did not write a schema (is this a PGO-capable compiler?)")
        fields, ids = parse_schema(schema)
        if fields["source"] != shash or fields["opt"] != str(args.opt) or fields["target"] != args.target:
            die("training schema does not bind the requested source/opt/target")
        count = parse_uint(fields["blocks"])
        if count <= 0:
            die("training schema has no instrumented blocks")
        make_helper(count, raw, helper_c)
        run(["cc", "-O2", "-c", str(helper_c), "-o", str(helper_o)])
        run(["cc", "-o", str(train_exe), str(asm), str(helper_o), str(rt),
             "-lm", "-ldl", "-lpthread"])
        run_args = list(args.run_args)
        if run_args and run_args[0] == "--":
            run_args = run_args[1:]
        run([str(train_exe)] + run_args)
        if not raw.is_file():
            die("training executable did not write counts (did it exit normally?)")
        values = []
        for ln in raw.read_text().splitlines():
            if ln == "":
                die("empty counter line")
            values.append(int(ln))
        if len(values) != count:
            die("counter count mismatch: expected " + str(count) + " got " + str(len(values)))
        for v in values:
            if v < 0:
                die("negative counter")
        out = ["PYADAMAS-PGO 1",
               "source " + fields["source"],
               "opt " + fields["opt"],
               "target " + fields["target"],
               "cfg " + fields["cfg"],
               "blocks " + str(count)]
        for ident in range(count):
            fidx, bi = ids[ident]
            out.append("block " + str(fidx) + " " + str(bi) + " " + str(values[ident]))
        profile.write_text("\n".join(out) + "\n")
    print("profile: " + str(profile))


def build(args):
    if args.opt not in (2, 3):
        die("--opt must be 2 or 3")
    if args.target != SUPPORTED_TARGET:
        die("unsupported target: " + args.target)
    if os.environ.get("PYADAMAS_LTO") == "1":
        die("PGO cannot be combined with PYADAMAS_LTO=1")
    compiler = Path(args.compiler).resolve()
    source = Path(args.source).resolve()
    profile = Path(args.profile).resolve()
    output = Path(args.output).resolve()
    if not compiler.is_file():
        die("compiler missing: " + str(compiler))
    if not source.is_file():
        die("source missing: " + str(source))
    if not profile.is_file():
        die("profile missing: " + str(profile))
    if profile.stat().st_size > MAX_PROFILE_BYTES:
        die("profile too large")
    if not profile.read_text().startswith("PYADAMAS-PGO 1\n"):
        die("bad profile header")
    rt = compiler.parent / "rt.o"
    if not rt.is_file():
        die("runtime object missing: " + str(rt))
    fields, blocks = read_fields(profile)
    if len(blocks) == 0:
        die("empty profile")
    shash = source_hash(source)
    for key in ("source", "opt", "target", "cfg", "blocks"):
        if key not in fields:
            die("missing profile field: " + key)
    declared = parse_uint(fields["blocks"])
    if len(blocks) != declared or len(blocks) == 0:
        die("truncated or empty profile block list")
    if fields["source"] != shash:
        die("stale profile: source hash mismatch")
    if fields["opt"] != str(args.opt):
        die("stale profile: opt level mismatch")
    if fields["target"] != args.target:
        die("stale profile: target mismatch")
    with tempfile.TemporaryDirectory(prefix="pa-pgo-") as td:
        asm = Path(args.asm).resolve() if args.asm else Path(td) / "final.s"
        confirm = Path(td) / "confirm.txt"
        env = dict(os.environ)
        env.pop("PYADAMAS_PGO_TRAIN", None)
        env.pop("PYADAMAS_PGO_SCHEMA", None)
        env["PYADAMAS_CODEGEN_JOBS"] = "1"
        env["PYADAMAS_PGO_PROFILE"] = str(profile)
        env["PYADAMAS_PGO_SOURCE"] = shash
        env["PYADAMAS_PGO_OPT"] = str(args.opt)
        env["PYADAMAS_PGO_CONFIRM"] = str(confirm)
        proc = run_capture(compiler_args(compiler, source, asm, args.opt), env=env)
        if proc.returncode != 0:
            if proc.stderr:
                sys.stderr.write(proc.stderr)
            die("compiler failed")
        if not confirm.is_file():
            if proc.stderr:
                sys.stderr.write(proc.stderr)
            die("compiler did not confirm PGO consumption (old compiler, ignored profile, or parallel codegen bypass)")
        cfields, cblocks = read_confirm(confirm)
        status = cfields.get("status", "")
        if status == "ignored":
            reason = cfields.get("reason", "unsupported or stale profile")
            die("compiler ignored PGO profile: " + reason)
        if status == "no_hit":
            die("compiler consumed PGO profile but no branch matched (layout unchanged)")
        if status != "used":
            die("unexpected compiler PGO confirmation status: " + status)
        require_binding(cfields, fields)
        if cfields.get("cfg") != fields["cfg"] or cfields.get("profile_cfg") != fields["cfg"]:
            die("compiler PGO CFG does not match profile")
        try:
            used_branches = int(cfields.get("used_branches", "0"))
        except ValueError:
            die("bad compiler PGO branch count")
        if used_branches <= 0:
            die("compiler consumed PGO profile but no branch matched (layout unchanged)")
        profile_keys = {(fidx, bi) for fidx, bi, _value in blocks}
        if cblocks != profile_keys:
            die("compiler actual PGO block set does not match profile")
        if parse_uint(cfields.get("blocks", "0")) != len(profile_keys):
            die("compiler PGO block count does not match profile")
        print("compiler PGO confirmed: branches=" + str(used_branches))
        text = asm.read_text()
        if "pa_pgo_counts" in text:
            die("final assembly unexpectedly contains PGO probes")
        run(["cc", "-o", str(output), str(asm), str(rt), "-lm", "-ldl", "-lpthread"])
    print("output: " + str(output))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    tr = sub.add_parser("train", help="build/run instrumented training executable and write a profile")
    tr.add_argument("--compiler", required=True)
    tr.add_argument("--source", required=True)
    tr.add_argument("--opt", type=int, required=True)
    tr.add_argument("--target", default=SUPPORTED_TARGET)
    tr.add_argument("--profile", required=True)
    tr.add_argument("--train-exe", default=None)
    tr.add_argument("run_args", nargs=argparse.REMAINDER)
    tr.set_defaults(func=train)
    bu = sub.add_parser("build", help="compile final probe-free executable consuming a profile")
    bu.add_argument("--compiler", required=True)
    bu.add_argument("--source", required=True)
    bu.add_argument("--opt", type=int, required=True)
    bu.add_argument("--target", default=SUPPORTED_TARGET)
    bu.add_argument("--profile", required=True)
    bu.add_argument("--output", required=True)
    bu.add_argument("--asm", default=None)
    bu.set_defaults(func=build)
    args = ap.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
