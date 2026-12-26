#!/usr/bin/env python3
"""Regression tests for selfhost_switch_verify's tests_run_sample.

Covers three regressions: (1) per-case header switches (type-tags/lang-gaps/...) must
reach the compile and run env; (2) wrapper/reference compiler build failures and
timeouts must count as failures, never skip/PASS; (3) selfhost/fallback counts follow
the default wrapper's actual markers (fallback includes failed cases with reasons),
rather than hiding build failures behind an "ok set" fallback rate.
Fake wrapper/reference compiler scripts (parse -o and emit an echo artifact) drive
sample_one/part_tests_run without real selfhost artifacts, finishing in seconds.
"""

import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import selfhost_switch_verify as v  # noqa: E402


def write_exec(path, text):
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    os.chmod(path, 0o755)


FAKE_WRAPPER = r'''#!/usr/bin/env python3
import os, sys
args = sys.argv[1:]
log = os.environ.get("FAKE_LOG")
if log:
    with open(log, "a", encoding="utf-8") as f:
        f.write("%s|NF=%s|UG=%s|TT=%s|LG=%s\n" % (
            " ".join(args),
            os.environ.get("PYADAMAS_NO_FALLBACK", ""),
            os.environ.get("PYADAMAS_SELFHOST_UNGATED", ""),
            os.environ.get("PYADAMAS_TYPE_TAGS", ""),
            os.environ.get("PYADAMAS_LANG_GAPS", "")))
case = args[-1]
out = args[args.index("-o") + 1]
name = os.path.basename(case)
def write_prog(payload="OK", rc=0):
    if "nondet" in name:
        ctr = out + ".ctr"
        with open(out, "w", encoding="utf-8") as f:
            f.write("#!/bin/sh\nn=$(cat %s 2>/dev/null || echo 0)\necho $((n+1)) > %s\necho N$n\n" % (ctr, ctr))
    else:
        with open(out, "w", encoding="utf-8") as f:
            f.write("#!/bin/sh\necho %s\nexit %d\n" % (payload, rc))
    os.chmod(out, 0o755)
def fallback(reason):
    sys.stderr.write("pyadamas_selfhost: 自举路径不可用（" + reason + "）→ 自动回退 C++ stage0（PYADAMAS_NO_FALLBACK=1 可关闭）\n")
    write_prog()
    sys.exit(0)
if "wrapperfail" in name:
    sys.stderr.write("pyadamas_selfhost: 自举路径不可用（自举产物汇编失败（fake as）），且找不到 C++ stage0\n")
    sys.exit(2)
if "fallbackseed" in name:
    fallback("自举编译器拒绝/不支持 rc=1（unsupported: fake）")
if "fallbackgate" in name:
    fallback("自举 asm 与 stage0 -O2（契约 env）不一致：fake")
if "fallbackas" in name:
    fallback("自举产物汇编失败（fake as）")
if "fallbacklink" in name:
    fallback("自举产物链接失败（fake ld）")
if "wrong" in name:
    write_prog("WRONG")
elif "crashrun" in name:
    write_prog("OK", 139)
else:
    write_prog()
'''

FAKE_STAGE0 = r'''#!/usr/bin/env python3
import os, sys
args = sys.argv[1:]
log = os.environ.get("FAKE_LOG")
if log:
    with open(log, "a", encoding="utf-8") as f:
        f.write("STAGE0|TT=%s|LG=%s\n" % (
            os.environ.get("PYADAMAS_TYPE_TAGS", ""),
            os.environ.get("PYADAMAS_LANG_GAPS", "")))
case = args[-1]
out = args[args.index("-o") + 1]
if "stage0fail" in os.path.basename(case):
    sys.stderr.write("fake stage0: cannot compile\n")
    sys.exit(1)
with open(out, "w", encoding="utf-8") as f:
    f.write("#!/bin/sh\necho OK\n")
os.chmod(out, 0o755)
'''


class SampleTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="verify-test-")
        self.old_root = v.ROOT
        self.old_tmpdir = tempfile.tempdir
        self.old_log = os.environ.get("FAKE_LOG")
        tempfile.tempdir = self.tmp
        self.log = os.path.join(self.tmp, "calls.log")
        os.environ["FAKE_LOG"] = self.log
        os.environ["PYADAMAS_LEAK"] = "1"  # must be stripped by base_env
        self.paths = {
            "wrapper": os.path.join(self.tmp, "wrapper"),
            "stage0": os.path.join(self.tmp, "stage0"),
        }
        write_exec(self.paths["wrapper"], FAKE_WRAPPER)
        write_exec(self.paths["stage0"], FAKE_STAGE0)
        self.cases = os.path.join(self.tmp, "cases")
        os.makedirs(self.cases)

    def tearDown(self):
        v.ROOT = self.old_root
        tempfile.tempdir = self.old_tmpdir
        if self.old_log is None:
            os.environ.pop("FAKE_LOG", None)
        else:
            os.environ["FAKE_LOG"] = self.old_log
        os.environ.pop("PYADAMAS_LEAK", None)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def case(self, name, header=""):
        path = os.path.join(self.cases, name)
        with open(path, "w", encoding="utf-8") as f:
            f.write(header + "print(1)\n")
        return path

    def run_one(self, name, header=""):
        return v.sample_one(self.case(name, header), 0, self.paths, self.tmp)

    def test_case_env_header_and_isolation(self):
        case = self.case("ok_flags.py", "# pyadamas: type-tags\n# pyadamas: lang-gaps\n")
        env, flags = v.case_run_env(case)
        self.assertEqual(flags, ["type-tags", "lang-gaps"])
        self.assertEqual(env["PYADAMAS_TYPE_TAGS"], "1")
        self.assertEqual(env["PYADAMAS_LANG_GAPS"], "1")
        self.assertNotIn("PYADAMAS_LEAK", env)
        self.assertEqual(env["LC_ALL"], "C")

    def test_ok_keeps_default_wrapper_env_and_case_header(self):
        r = self.run_one("ok_flags.py", "# pyadamas: type-tags\n# pyadamas: lang-gaps\n")
        self.assertEqual(r["kind"], "ok")
        self.assertFalse(r["fallback"])
        self.assertTrue(r["flags"])
        with open(self.log, "r", encoding="utf-8") as f:
            text = f.read()
        self.assertIn("NF=|UG=|TT=1|LG=1", text)
        self.assertIn("STAGE0|TT=1|LG=1", text)

    def test_fallback_is_counted_with_reason(self):
        r = self.run_one("fallbackseed_case.py")
        self.assertEqual(r["kind"], "ok")
        self.assertTrue(r["fallback"])
        self.assertEqual(r["reason"], "seed_reject")
        self.assertIn("自举编译器拒绝/不支持", r["reason_text"])

    def test_gate_fallback_reason(self):
        r = self.run_one("fallbackgate_case.py")
        self.assertEqual(r["kind"], "ok")
        self.assertEqual(r["reason"], "gate_mismatch")

    def test_asm_and_link_fallback_reasons(self):
        self.assertEqual(self.run_one("fallbackas_case.py")["reason"], "as_fail")
        self.assertEqual(self.run_one("fallbacklink_case.py")["reason"], "link_fail")

    def test_wrapper_failure_is_hard_failure(self):
        r = self.run_one("wrapperfail_case.py")
        self.assertEqual(r["kind"], "wrapper_fail")
        self.assertEqual(r["fail_kind"], "wrapper_fail")
        self.assertFalse(r["fallback"])

    def test_stage0_failure_is_not_skip(self):
        r = self.run_one("stage0fail_case.py")
        self.assertEqual(r["kind"], "stage0_build_fail")
        self.assertEqual(r["fail_kind"], "stage0_build_fail")
        self.assertIn("rc=1", r["detail"])

    def test_wrong_selfhost_output_is_mismatch(self):
        self.assertEqual(self.run_one("wrong_case.py")["kind"], "mismatch")

    def test_crashing_selfhost_output_is_mismatch(self):
        self.assertEqual(self.run_one("crashrun_case.py")["kind"], "mismatch")

    def test_matching_failures_cannot_pass(self):
        orig = v.run
        def fake(cmd, **kw):
            if cmd[0].endswith(".bin"):
                return subprocess.CompletedProcess(cmd, 139, b"", b"")
            return orig(cmd, **kw)
        v.run = fake
        try:
            self.assertEqual(self.run_one("both_failed.py")["kind"], "mismatch")
        finally:
            v.run = orig

    def test_unstable_output_is_nondet(self):
        self.assertEqual(self.run_one("nondet_case.py")["kind"], "nondet")

    def test_wrapper_timeout_is_hard_failure(self):
        orig = v.run
        def fake(cmd, **kw):
            return subprocess.CompletedProcess(cmd, 124, b"", b"timeout")
        v.run = fake
        try:
            r = self.run_one("ok_timeout.py")
        finally:
            v.run = orig
        self.assertEqual(r["kind"], "wrapper_fail")
        self.assertEqual(r["fail_kind"], "build_timeout")

    def test_stage0_timeout_is_hard_failure(self):
        orig = v.run
        def fake(cmd, **kw):
            if cmd[0] == self.paths["stage0"]:
                return subprocess.CompletedProcess(cmd, 124, b"", b"timeout")
            return orig(cmd, **kw)
        v.run = fake
        try:
            r = self.run_one("ok_stage0_timeout.py")
        finally:
            v.run = orig
        self.assertEqual(r["kind"], "stage0_build_fail")
        self.assertEqual(r["fail_kind"], "build_timeout")

    def test_program_run_timeout_is_hard_failure(self):
        orig = v.run
        def fake(cmd, **kw):
            if cmd[0].endswith("self.bin") or cmd[0].endswith("s0.bin"):
                return subprocess.CompletedProcess(cmd, 124, b"", b"timeout")
            return orig(cmd, **kw)
        v.run = fake
        try:
            r = self.run_one("ok_runtime_hang.py")
        finally:
            v.run = orig
        self.assertEqual(r["kind"], "run_timeout")
        self.assertEqual(r["fail_kind"], "run_timeout")

    def test_fallback_reason_parser_and_tags(self):
        stderr = ("pyadamas_selfhost: 自举路径不可用（自举编译器拒绝/不支持 rc=1"
                  "（unsupported: x））→ 自动回退 C++ stage0（PYADAMAS_NO_FALLBACK=1 可关闭）\n").encode()
        reason = v.fallback_reason(stderr)
        self.assertEqual(reason, "自举编译器拒绝/不支持 rc=1（unsupported: x）")
        self.assertEqual(v.fallback_reason_tag(reason), "seed_reject")
        self.assertEqual(v.fallback_reason_tag("自举 check 拒绝（x）"), "check_reject")
        self.assertEqual(v.fallback_reason_tag("自举产物汇编失败（x）"), "as_fail")
        self.assertEqual(v.fallback_reason_tag("自举产物链接失败（x）"), "link_fail")
        self.assertEqual(v.fallback_reason_tag("自举 asm 与 stage0 -O2（契约 env）不一致"), "gate_mismatch")
        self.assertEqual(v.fallback_reason_tag("自举只支持 -O0/-O2"), "unsupported_mode")
        self.assertEqual(v.fallback_reason_tag("找不到自举二进制"), "env_missing_seed")
        self.assertEqual(v.fallback_reason_tag("未知"), "other")
        self.assertEqual(v.fallback_reason_tag(""), "unknown")

    def test_summarize_counts_fallback_across_failures(self):
        results = [
            {"name": "a", "kind": "ok", "fallback": False},
            {"name": "b", "kind": "ok", "fallback": True, "reason": "seed_reject",
             "reason_text": "unsup"},
            {"name": "c", "kind": "mismatch", "fallback": True, "reason": "gate_mismatch",
             "reason_text": "gate", "detail": "diff"},
            {"name": "d", "kind": "wrapper_fail", "fallback": False,
             "fail_kind": "wrapper_fail", "detail": "wf"},
            {"name": "e", "kind": "stage0_build_fail", "fallback": True, "reason": "as_fail",
             "reason_text": "as", "fail_kind": "stage0_build_fail", "detail": "s0"},
            {"name": "f", "kind": "nondet", "fallback": False},
            {"name": "g", "kind": "unknown_new_kind", "fallback": False},
        ]
        s = v.summarize_sample_results(results)
        self.assertEqual(s["total"], 7)
        self.assertEqual(s["pass"], 2)
        self.assertEqual(s["selfhost"], 2)  # a + f (f is nondeterministic on the self-built path)
        self.assertEqual(s["selfhost_pass"], 1)
        self.assertEqual(s["fallback"], 3)  # b + c + e; failures also count toward fallback
        self.assertEqual(s["fail"], 4)      # c + d + e + unknown
        self.assertEqual(s["fallback_reasons"], {"as_fail": 1, "gate_mismatch": 1, "seed_reject": 1})
        self.assertEqual(s["fallback_cases"], ["b", "c", "e"])
        self.assertIn("d", s["build_fail_cases"])
        self.assertIn("g", s["build_fail_cases"])
        self.assertEqual(s["skipped_or_other"], ["f"])
        self.assertEqual(s["pass"] + s["fail"] + len(s["skipped_or_other"]), 7)

    def test_part_tests_run_end_to_end(self):
        root = os.path.join(self.tmp, "root")
        run_dir = os.path.join(root, "tests", "run")
        os.makedirs(run_dir)
        for name, header in (
                ("a_ok.py", "# pyadamas: type-tags\n"),
                ("b_fallbackseed.py", ""),
                ("c_wrong.py", ""),
                ("d_wrapperfail.py", ""),
                ("e_stage0fail.py", "")):
            with open(os.path.join(run_dir, name), "w", encoding="utf-8") as f:
                f.write(header + "print(1)\n")
        v.ROOT = root
        out = v.part_tests_run(self.paths, quick=False, jobs=1, target0=5)
        o0 = out["-O0"]
        self.assertEqual(o0["total"], 5)
        self.assertEqual(o0["pass"], 2)
        self.assertEqual(o0["selfhost"], 2)  # a_ok + c_wrong (failures on the self-built path count as covered)
        self.assertEqual(o0["selfhost_pass"], 1)
        self.assertEqual(o0["fallback"], 1)
        self.assertEqual(o0["fail"], 3)
        self.assertEqual(o0["fallback_cases"], ["b_fallbackseed.py"])
        self.assertIn("c_wrong.py", o0["mismatch_cases"])
        self.assertIn("d_wrapperfail.py", o0["build_fail_cases"])
        self.assertIn("e_stage0fail.py", o0["build_fail_cases"])
        self.assertEqual(o0["mode"], "wrapper default (equivalence gate + auto fallback)")
        self.assertEqual(o0["pass"] + o0["fail"] + len(o0["skipped_or_other"]), o0["total"])
        o2 = out["-O2"]
        self.assertEqual(o2["total"], 2)
        self.assertEqual(o2["pass"], 1)
        self.assertEqual(o2["fail"], 1)


class CheckedModulesTest(unittest.TestCase):
    """Drive the real wrapper; only the two compilers are stand-ins."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="checked modules ")
        self.addCleanup(tmp.cleanup)
        self.d = d = Path(tmp.name)
        self.driver = d / "bin" / "pyadamas"
        self.driver.parent.mkdir()
        shutil.copy2(Path(HERE) / "pyadamas_selfhost.sh", self.driver)
        (d / "bin/rt.o").write_bytes(b"")
        self.src = d / "main.py"
        self.src.touch()
        # The real assembler and linker must consume the seed assembly, not
        # either deliberately invalid cached object. Two names in reverse order.
        fake = r'''#!/usr/bin/env python3
import os, sys
from pathlib import Path
mode = sys.argv[1]
src = Path(sys.argv[-1])
case = src.read_text()
entry = """.text
.globl main
main:
    leaq pyadamas$root$v$0$ready(%rip), %rdi
    jmp leaf_value
"""
if mode == "asm":
    sys.stdout.write(entry)
elif mode == "build" and "-c" not in sys.argv:
    print("reference fallback")
    sys.exit(0)
else:
    seed = mode == "check"
    if seed:
        assert "--emit-entry" in sys.argv
        sys.stdout.write(entry + ("# closure" if case == "closure" else ""))
    assert seed or (mode == "build" and "-c" in sys.argv and "--rebuild" in sys.argv)
    cache = Path(os.environ["PYADAMAS_MODCACHE" if seed else "PYADAMAS_CACHE_DIR"])
    def emit(name, text, key="hash"):
        sub = cache / (name + ("-" if seed else "-v0-") + key)
        sub.mkdir(parents=True)
        (sub / "mod.s").write_text(text)
        (sub / "mod.o").write_bytes(b"not an object")
    if not seed:
        suffix = {"entry": "# changed", "closure": "# closure"}.get(case, "")
        emit("_1_1entry_1_1", entry + suffix)
    if seed and case == "reject":
        sys.exit(2)
    emit("root", ".globl pyadamas$root$v$0$ready\npyadamas$root$v$0$ready:\n .quad leaf_value\n")
    if not seed or case != "missing":
        text = ".globl leaf_value\nleaf_value:\n xor %eax,%eax\n ret\n"
        if seed and case == "diff":
            text += "# changed"
        emit("other" if seed and case == "rename" else "leaf", text)
        if seed and case == "duplicate":
            emit("leaf", text, "second")
'''
        for name in ("pyadamas-selfhost", "pyadamas-stage0"):
            write_exec(d / "bin" / name, fake)

    def build(self, case, strict=True):
        self.src.write_text(case)
        env = dict(PATH=os.environ["PATH"], TMPDIR=str(self.d),
                   PYADAMAS_SELFHOST_STRICT="1", PYADAMAS_NO_FALLBACK=str(int(strict)))
        return subprocess.run([self.driver, "build", "-o", self.d / "out", self.src],
                              env=env, capture_output=True, timeout=15)

    def test_links_only_checked_assembly(self):
        for case in ("match", "closure"):
            p = self.build(case)
            self.assertEqual(p.returncode, 0, p.stderr)
            subprocess.run([self.d / "out"], check=True, timeout=5)

    def test_default_builds_once_without_reference_or_rerunning_failure(self):
        marker = self.d / "actions"
        seed = self.d / "bin/pyadamas-selfhost"
        ref = self.d / "bin/pyadamas-stage0"
        write_exec(ref, "#!/bin/sh\necho reference >> actions\nexit 99\n")
        write_exec(seed, """#!/bin/sh
set -eu
echo "$1" >> actions
test "$1" = build
while [ "$1" != -o ]; do shift; done
printf '%s\\n' '#!/bin/sh' 'echo ran >> actions' 'exit 7' > "$2"
chmod +x "$2"
""")
        p = subprocess.run([self.driver, "run", self.src], cwd=self.d,
                           env=dict(PATH=os.environ["PATH"]), capture_output=True, timeout=15)
        self.assertEqual(p.returncode, 7, p.stderr)
        self.assertEqual(marker.read_text().splitlines(), ["build", "ran"])

    def test_default_build_failure_still_honors_fallback_policy(self):
        write_exec(self.d / "bin/pyadamas-selfhost", "#!/bin/sh\nexit 2\n")
        for strict in (True, False):
            p = subprocess.run([self.driver, "build", self.src], cwd=self.d,
                               env=dict(PATH=os.environ["PATH"], PYADAMAS_NO_FALLBACK=str(int(strict))),
                               capture_output=True, timeout=15)
            self.assertEqual(p.returncode, 2 if strict else 0, p.stderr)
            self.assertEqual(p.stdout, b"" if strict else b"reference fallback\n")

    def test_dependency_gate_fails_closed(self):
        for case in ("entry", "missing", "rename", "duplicate", "diff", "reject"):
            with self.subTest(case=case):
                p = self.build(case)
                self.assertEqual(p.returncode, 2, p.stderr)
                self.assertFalse((self.d / "out").exists())
                p = self.build(case, strict=False)
                self.assertEqual((p.returncode, p.stdout), (0, b"reference fallback\n"))
                tag = v.fallback_reason_tag(v.fallback_reason(p.stderr))
                self.assertEqual(tag, "module_reject" if case == "reject" else "module_mismatch")
                self.assertFalse(list(self.d.glob("pyadamas-sh.*")))


if __name__ == "__main__":
    unittest.main(verbosity=2)
