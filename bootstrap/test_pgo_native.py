"""P31 real offline PGO training/final layout tests (accepts candidate binary)."""

from pathlib import Path
import hashlib
import os
import re
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
COMPILER = Path(os.environ.get("PYADAMAS_BUILD_DIR", "build/native")).resolve() / "pyadamas"
SOURCE = ROOT / "bootstrap/pgo_cases/hot.py"
TOOL = ROOT / "tools/pgo.py"


def clean_env(extra=None):
    env = dict(os.environ)
    for key in ("PYADAMAS_PGO_PROFILE", "PYADAMAS_PGO_TRAIN", "PYADAMAS_PGO_SCHEMA",
                "PYADAMAS_PGO_SOURCE", "PYADAMAS_PGO_OPT", "PYADAMAS_PGO_CONFIRM",
                "PYADAMAS_CODEGEN_JOBS", "PYADAMAS_LTO"):
        env.pop(key, None)
    if extra:
        env.update(extra)
    return env


def run_tool(args, extra_env=None):
    return subprocess.run([sys.executable, str(TOOL)] + args,
                          env=clean_env(extra_env), capture_output=True, text=True)


def run_compiler(compiler, source, asm, env):
    return subprocess.run([str(compiler), str(source), str(asm),
                           "--mode=canonical", "--opt-level=2", "--opt=pipe"],
                          env=env, capture_output=True, text=True)


def link_run(asm, exe, arg):
    rt = COMPILER.parent / "rt.o"
    subprocess.run(["cc", "-o", str(exe), str(asm), str(rt),
                    "-lm", "-ldl", "-lpthread"], check=True)
    return subprocess.check_output([str(exe), arg], text=True).strip()


def hot_labels(asm):
    start = asm.find("# ---- hot_")
    if start < 0:
        raise AssertionError("missing hot function asm")
    end = asm.find("# ---- ", start + 1)
    sec = asm[start:end if end >= 0 else len(asm)]
    return re.findall(r"\.Lf\d+_b\d+:", sec)


def profile_fields(text):
    fields = {}
    blocks = {}
    for ln in text.splitlines()[1:]:
        parts = ln.split()
        if parts and parts[0] == "block":
            blocks[(int(parts[1]), int(parts[2]))] = int(parts[3])
        elif len(parts) == 2:
            fields[parts[0]] = parts[1]
    return fields, blocks


class PgoNativeTests(unittest.TestCase):
    def test_two_training_runs_reverse_hot_fallthrough(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            cpython = {arg: subprocess.check_output(
                [sys.executable, str(SOURCE), arg], text=True).strip()
                for arg in ("1", "0")}
            profiles = {}
            finals = {}
            for arg in ("1", "0"):
                profile = tmp / ("profile_" + arg + ".pgo")
                train = run_tool(["train", "--compiler", str(COMPILER),
                                  "--source", str(SOURCE), "--opt", "2",
                                  "--profile", str(profile), "--", arg])
                self.assertEqual(train.returncode, 0, train.stderr)
                self.assertTrue(profile.is_file())
                text = profile.read_text()
                fields, blocks = profile_fields(text)
                self.assertEqual(text.splitlines()[0], "PYADAMAS-PGO 1")
                self.assertEqual(fields["source"], hashlib.sha256(SOURCE.read_bytes()).hexdigest())
                self.assertEqual(fields["opt"], "2")
                self.assertEqual(fields["target"], "x86_64-sysv")
                self.assertGreater(int(fields["blocks"]), 0)
                self.assertEqual(len(blocks), int(fields["blocks"]))
                hot_counts = [v for (fidx, _bi), v in blocks.items() if fidx == 1]
                self.assertIn(700000, hot_counts)
                profiles[arg] = profile
                final = tmp / ("final_" + arg)
                asm = tmp / ("final_" + arg + ".s")
                build = run_tool(["build", "--compiler", str(COMPILER),
                                  "--source", str(SOURCE), "--opt", "2",
                                  "--profile", str(profile), "--output", str(final),
                                  "--asm", str(asm)])
                self.assertEqual(build.returncode, 0, build.stderr)
                text = asm.read_text()
                self.assertNotIn("pa_pgo_counts", text)
                self.assertEqual(link_run(asm, final, arg), cpython[arg])
                self.assertEqual(link_run(asm, final, "0" if arg == "1" else "1"),
                                 cpython["0" if arg == "1" else "1"])
                finals[arg] = (asm, final)
            true_labels = hot_labels(finals["1"][0].read_text())
            false_labels = hot_labels(finals["0"][0].read_text())
            self.assertEqual(len(true_labels), 3)
            self.assertEqual(len(false_labels), 3)
            self.assertTrue(true_labels[0].endswith("_b0:"))
            self.assertTrue(false_labels[0].endswith("_b0:"))
            self.assertTrue(true_labels[1].endswith("_b2:"))
            self.assertTrue(false_labels[1].endswith("_b1:"))
            self.assertNotEqual(true_labels, false_labels)

    def test_tool_rejects_stale_empty_bad_and_unsupported_inputs(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            profile = tmp / "good.pgo"
            train = run_tool(["train", "--compiler", str(COMPILER),
                              "--source", str(SOURCE), "--opt", "2",
                              "--profile", str(profile), "--", "1"])
            self.assertEqual(train.returncode, 0, train.stderr)
            out = tmp / "out"
            stale = tmp / "stale.py"
            stale.write_text(SOURCE.read_text() + "\n# stale source\n")
            proc = run_tool(["build", "--compiler", str(COMPILER),
                             "--source", str(stale), "--opt", "2",
                             "--profile", str(profile), "--output", str(out)])
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("stale profile", proc.stderr)
            proc = run_tool(["build", "--compiler", str(COMPILER),
                             "--source", str(SOURCE), "--opt", "3",
                             "--profile", str(profile), "--output", str(out)])
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("opt level mismatch", proc.stderr)
            empty = tmp / "empty.pgo"
            empty.write_text("")
            proc = run_tool(["build", "--compiler", str(COMPILER),
                             "--source", str(SOURCE), "--opt", "2",
                             "--profile", str(empty), "--output", str(out)])
            self.assertNotEqual(proc.returncode, 0)
            truncated = tmp / "truncated.pgo"
            lines = profile.read_text().splitlines()
            truncated.write_text("\n".join(lines[:-1]) + "\n")
            proc = run_tool(["build", "--compiler", str(COMPILER),
                             "--source", str(SOURCE), "--opt", "2",
                             "--profile", str(truncated), "--output", str(out)])
            self.assertNotEqual(proc.returncode, 0)
            huge = tmp / "huge.pgo"
            huge.write_text("x" * (4 * 1024 * 1024 + 1))
            proc = run_tool(["build", "--compiler", str(COMPILER),
                             "--source", str(SOURCE), "--opt", "2",
                             "--profile", str(huge), "--output", str(out)])
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("too large", proc.stderr)
            proc = run_tool(["build", "--compiler", str(COMPILER),
                             "--source", str(SOURCE), "--opt", "2",
                             "--target", "x86_64-win64", "--profile", str(profile),
                             "--output", str(out)])
            self.assertNotEqual(proc.returncode, 0)
            proc = run_tool(["build", "--compiler", str(COMPILER),
                             "--source", str(SOURCE), "--opt", "2",
                             "--profile", str(profile), "--output", str(out)],
                            extra_env={"PYADAMAS_LTO": "1"})
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("LTO", proc.stderr)
            good = profile.read_text().splitlines()
            bad_profiles = {
                "dupfield": good[:2] + [good[1]] + good[2:],
                "unknown": good + ["what x"],
                "negative": [ln.replace("block 1 0 700000", "block 1 0 -1") for ln in good],
                "dupblock": good + [good[-1]],
                "hugecount": [ln.replace("block 1 0 700000", "block 1 0 1152921504606846977") for ln in good],
                "cfg": [ln.replace("cfg ", "cfg 0", 1) for ln in good],
                "nohit": [" ".join(ln.split()[:3] + ["0"]) if ln.startswith("block ") else ln for ln in good],
            }
            for label, lines in bad_profiles.items():
                p = tmp / (label + ".pgo")
                p.write_text("\n".join(lines) + "\n")
                proc = run_tool(["build", "--compiler", str(COMPILER),
                                 "--source", str(SOURCE), "--opt", "2",
                                 "--profile", str(p), "--output", str(out)])
                self.assertNotEqual(proc.returncode, 0, label)
                if label == "nohit":
                    self.assertIn("no branch matched", proc.stderr)
                if label == "cfg":
                    self.assertIn("ignored", proc.stderr)

    def test_tool_requires_compiler_confirmation(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            profile = tmp / "good.pgo"
            train = run_tool(["train", "--compiler", str(COMPILER),
                              "--source", str(SOURCE), "--opt", "2",
                              "--profile", str(profile), "--", "1"])
            self.assertEqual(train.returncode, 0, train.stderr)
            fake_dir = tmp / "fake"
            fake_dir.mkdir()
            fake = fake_dir / "pyadamas"
            fake.write_text("#!/usr/bin/env python3\nimport sys\nfrom pathlib import Path\nPath(sys.argv[2]).write_text('')\n")
            fake.chmod(0o755)
            (fake_dir / "rt.o").write_bytes(b"")
            proc = run_tool(["build", "--compiler", str(fake),
                             "--source", str(SOURCE), "--opt", "2",
                             "--profile", str(profile), "--output", str(tmp / "out")])
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("did not confirm PGO consumption", proc.stderr)

    def test_direct_compiler_ignores_bad_or_stale_cfg_profiles(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            profile = tmp / "good.pgo"
            train = run_tool(["train", "--compiler", str(COMPILER),
                              "--source", str(SOURCE), "--opt", "2",
                              "--profile", str(profile), "--", "1"])
            self.assertEqual(train.returncode, 0, train.stderr)
            expected = subprocess.check_output([sys.executable, str(SOURCE), "1"], text=True).strip()
            sh = hashlib.sha256(SOURCE.read_bytes()).hexdigest()
            cases = {
                "truncated": "PYADAMAS-PGO 1\nsource " + sh + "\nopt 2\ntarget x86_64-sysv\ncfg 0\nblocks 2\nblock 1 0 1\n",
                "cfg": profile.read_text().replace("cfg ", "cfg 0", 1),
                "dupfield": profile.read_text().replace("source ", "source " + sh + "\nsource ", 1),
                "unknown": profile.read_text() + "what x\n",
                "negative": profile.read_text().replace("block 1 0 700000", "block 1 0 -1"),
                "dupblock": profile.read_text() + profile.read_text().splitlines()[-1] + "\n",
                "hugecount": profile.read_text().replace("block 1 0 700000", "block 1 0 1152921504606846977"),
            }
            for label, text in cases.items():
                p = tmp / (label + ".pgo")
                p.write_text(text)
                asm = tmp / (label + ".s")
                exe = tmp / (label + ".out")
                env = clean_env({"PYADAMAS_PGO_PROFILE": str(p),
                                 "PYADAMAS_PGO_SOURCE": sh, "PYADAMAS_PGO_OPT": "2"})
                proc = run_compiler(COMPILER, SOURCE, asm, env)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertIn("PGO ignored", proc.stderr)
                self.assertNotIn("pa_pgo_counts", asm.read_text())
                self.assertEqual(link_run(asm, exe, "1"), expected)


if __name__ == "__main__":
    if len(sys.argv) > 1 and not sys.argv[1].startswith("-"):
        COMPILER = Path(sys.argv.pop(1)).resolve()
    unittest.main()
