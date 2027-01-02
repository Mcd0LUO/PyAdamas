"""Reproducible release archives: byte-identical output across runs and hosts."""
import os
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest
import zipfile
from unittest.mock import patch

import repro_archive


class ReproArchiveTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        tree = self.root / "tree"
        (tree / "bin").mkdir(parents=True)
        (tree / "share").mkdir()
        (tree / "bin" / "tool").write_bytes(b"#!/bin/sh\necho hi\n")
        (tree / "bin" / "tool").chmod(0o755)
        (tree / "share" / "data.txt").write_bytes(b"payload\n")
        (self.root / "README").write_bytes(b"readme\n")
        # Skew timestamps so a non-normalizing writer would leak them.
        for index, path in enumerate(sorted(self.root.rglob("*"))):
            os.utime(path, (1_600_000_000 + index * 37, 1_600_000_000 + index * 37))
        self.items = [(tree, "pkg"), (self.root / "README", "pkg/README")]

    def test_tar_is_byte_identical_and_normalized(self):
        one = repro_archive.write_tar_gz(self.root / "one.tar.gz", self.items, 1700000000)
        two = repro_archive.write_tar_gz(self.root / "two.tar.gz", list(reversed(self.items)), 1700000000)
        self.assertEqual(one.read_bytes(), two.read_bytes())
        with tarfile.open(one, "r:gz") as tar:
            members = tar.getmembers()
            names = [m.name for m in members]
            self.assertEqual(names, sorted(names))
            self.assertIn("pkg/bin/tool", names)
            self.assertIn("pkg/share/data.txt", names)
            for member in members:
                self.assertEqual(member.mtime, 1700000000)
                self.assertEqual((member.uid, member.gid), (0, 0))
                self.assertEqual((member.uname, member.gname), ("", ""))
                self.assertFalse(member.name.startswith("/") or ".." in member.name.split("/"))
            by_name = {m.name: m for m in members}
            exec_mode = 0o644 if os.name == "nt" else 0o755
            self.assertEqual(by_name["pkg/bin/tool"].mode, exec_mode)
            self.assertEqual(by_name["pkg/share/data.txt"].mode, 0o644)
            self.assertEqual(by_name["pkg"].mode, 0o755)
            self.assertEqual(by_name["pkg"].isdir(), True)
        other_epoch = repro_archive.write_tar_gz(self.root / "three.tar.gz", self.items, 1700000001)
        self.assertNotEqual(one.read_bytes(), other_epoch.read_bytes())

    def test_zip_is_byte_identical_and_normalized(self):
        one = repro_archive.write_zip(self.root / "one.zip", self.items, 1700000000)
        two = repro_archive.write_zip(self.root / "two.zip", list(reversed(self.items)), 1700000000)
        self.assertEqual(one.read_bytes(), two.read_bytes())
        with zipfile.ZipFile(one) as stream:
            infos = stream.infolist()
            names = [i.filename for i in infos]
            self.assertEqual(names, sorted(names))
            self.assertNotIn("pkg/bin/", names)
            for info in infos:
                self.assertEqual(info.date_time, (2023, 11, 14, 22, 13, 20))
                self.assertEqual(info.create_system, 3)
            by_name = {i.filename: i for i in infos}
            exec_mode = 0o100644 if os.name == "nt" else 0o100755
            self.assertEqual(by_name["pkg/bin/tool"].external_attr >> 16, exec_mode)
            self.assertEqual(by_name["pkg/share/data.txt"].external_attr >> 16, 0o100644)
            self.assertEqual(stream.read("pkg/share/data.txt"), b"payload\n")
        # Pre-1980 epochs clamp to the earliest DOS timestamp instead of failing.
        old = repro_archive.write_zip(self.root / "old.zip", self.items, 0)
        with zipfile.ZipFile(old) as stream:
            self.assertEqual(stream.infolist()[0].date_time[0], 1980)

    def test_epoch_honours_source_date_epoch(self):
        with patch.dict(os.environ, {"SOURCE_DATE_EPOCH": "1234567890"}):
            self.assertEqual(repro_archive.release_epoch(), 1234567890)
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("SOURCE_DATE_EPOCH", None)
            self.assertEqual(repro_archive.release_epoch(), 0)
            self.assertEqual(repro_archive.release_epoch(42), 42)


if __name__ == "__main__":
    unittest.main()
