"""The seed is checked before execution; a raw offline copy follows the same rule."""
from pathlib import Path
import tempfile
import unittest

import build


class SeedTests(unittest.TestCase):
    def test_reject_wrong_binary(self):
        with tempfile.TemporaryDirectory() as work:
            source = Path(work) / "wrong"
            source.write_bytes(b"not a verified compiler")
            target = Path(work) / "seed"
            with self.assertRaisesRegex(SystemExit, "digest mismatch"):
                build.unpack(source, target)
            self.assertFalse(target.stat().st_mode & 0o111)

    def test_environment_isolation(self):
        from unittest.mock import patch
        with patch.dict("os.environ", PYADAMAS_FORCE_STAGE0="1", PYADAMAS_RT_O="wrong", CANON_IR_TEXT="1"):
            env = build.environment(Path("out"))
        self.assertNotIn("PYADAMAS_FORCE_STAGE0", env)
        self.assertNotIn("CANON_IR_TEXT", env)
        self.assertEqual(env["PYADAMAS_RT_O"], "out/rt.o")
        self.assertEqual(env["PYADAMAS_NO_FALLBACK"], "1")


if __name__ == "__main__":
    unittest.main()
