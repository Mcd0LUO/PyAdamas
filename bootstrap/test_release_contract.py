"""Exercise release job wiring and Bash checks without building or publishing."""

import hashlib
import os
from pathlib import Path
import re
import subprocess
import tempfile
import textwrap
import unittest


WORKFLOWS = Path(__file__).resolve().parents[1] / ".github/workflows"


def jobs(name):
    text = (WORKFLOWS / f"{name}.yml").read_text(encoding="utf-8")
    chunks = re.split(r"^  ([a-z-]+):$", text.split("\njobs:\n")[1], flags=re.M)
    return dict(zip(chunks[1::2], chunks[2::2], strict=True))


RELEASE = jobs("release")
CI = jobs("selfhost")


def script(job, marker):
    body = RELEASE[job].split(marker, 1)[1].split("run: |\n", 1)[1]
    return textwrap.dedent(body.split("\n      - ", 1)[0])


class ReleaseContract(unittest.TestCase):
    def test_tag_is_not_dispatch_branch(self):
        self.assertIn("ref: refs/tags/${{ inputs.tag || github.ref_name }}", RELEASE["resolve"])
        for platform in ("linux", "windows"):
            job = RELEASE[platform]
            self.assertIn("needs: resolve", job)
            self.assertIn("ref: ${{ needs.resolve.outputs.commit }}", job)
            for key in ("commit", "version", "digest"):
                self.assertIn(key + ": ${{ steps.record.outputs." + key + " }}", job)
                self.assertIn("${{ needs." + platform + ".outputs." + key + " }}", RELEASE["publish"])
        publish = RELEASE["publish"]
        self.assertIn("needs: [resolve, linux, windows]", publish)
        self.assertIn("ref: refs/tags/${{ needs.resolve.outputs.tag }}", publish)
        self.assertIn("tag_name: ${{ needs.resolve.outputs.tag }}", publish)
        self.assertLess(publish.index("Verify tag"), publish.index("action-gh-release"))

    def test_native_gates_before_packaging(self):
        win = "python bootstrap/gate.py --win64 --no-build"
        for workflow in (CI, RELEASE):
            for platform in ("linux", "windows"):
                self.assertIn("python-version: '3.14'", workflow[platform])
            self.assertIn(win, workflow["windows"])
            self.assertIn("build/win/gate-win64.json", workflow["windows"])
        for platform, gate in (("linux", "--release --no-build"), ("windows", win)):
            job = RELEASE[platform]
            self.assertLess(job.index(gate), job.index("tools/make_release"))
            self.assertLess(job.index("tools/make_release"), job.index("id: record"))


@unittest.skipUnless(os.name == "posix", "Linux release checks use Bash and sha256sum")
class ReleaseChecks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.env = dict(TAG="v0.953.5.20261226", PUSH_SHA="", COMMIT="abc",
                        GITHUB_OUTPUT="output", GITHUB_STEP_SUMMARY=str(self.root / "summary"))

    def check_script(self, body, success=True, **overrides):
        # Model the checked-out tag, independently of the workflow branch.
        git = "git() { case ${!#} in HEAD) echo abc;; refs/tags/v0.953.5.20261226^*|abc^*) echo abc;; *) return 1;; esac; }\n"
        result = subprocess.run(["bash", "-eo", "pipefail", "-c", git + body], cwd=self.root,
                                env=os.environ | self.env | overrides, capture_output=True, text=True)
        self.assertEqual(result.returncode == 0, success, result.stderr)

    def test_resolve_and_reject_wrong_push_or_missing_tag(self):
        body = script("resolve", "id: target")
        self.check_script(body, GITHUB_SHA="different-branch")
        self.assertEqual((self.root / "output").read_text(), "tag=v0.953.5.20261226\ncommit=abc\n")
        self.check_script(body, PUSH_SHA="abc")
        self.check_script(body, False, PUSH_SHA="different")
        self.check_script(body, False, TAG="v1.2.3")
        self.check_script(body, False, TAG="v0.953.5.20261226^{commit}")

    def test_record_and_verify_downloads(self):
        dist = self.root / "dist"
        dist.mkdir()
        for platform, exe, suffix in (("linux", "rel/pyadamas", "tar.gz"),
                                      ("windows", "win/pyadamas.exe", "zip")):
            driver = self.root / "build" / exe
            driver.parent.mkdir(parents=True)
            driver.write_text("#!/bin/sh\nprintf 'pyadamas 0.953.5.20261226\\r\\n'\n")
            driver.chmod(0o755)
            archive = dist / f"pyadamas-0.953.5.20261226-{platform}-x86_64.{suffix}"
            archive.write_bytes(platform.encode())
            digest = hashlib.sha256(archive.read_bytes()).hexdigest()
            sidecar = dist / (archive.name + ".sha256")
            sidecar.write_bytes(f"{digest}  {archive.name}\r\n".encode())
            self.check_script(script(platform, "id: record"), GITHUB_OUTPUT=platform)
            for line in (self.root / platform).read_text().splitlines():
                key, value = line.split("=", 1)
                self.env[f"{platform}_{key}".upper()] = value
        verify = script("publish", "Verify tag")
        self.check_script(verify)
        for field in ("COMMIT", "LINUX_COMMIT", "WINDOWS_VERSION", "LINUX_DIGEST"):
            self.check_script(verify, False, **{field: "wrong"})
        sidecar.write_text("incorrect")
        self.check_script(verify, False)
        sidecar.write_text(f"{digest}  {archive.name}\n")
        archive.write_bytes(b"changed")
        self.check_script(verify, False)


if __name__ == "__main__":
    unittest.main()
