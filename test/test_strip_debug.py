#!/usr/bin/env python3
"""Unit tests for the components/strip-debug build helper."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HELPER = ROOT / "components" / "strip-debug"


def _write_exe(path: Path, content: str) -> None:
    path.write_text(content, encoding="utf-8")
    path.chmod(0o755)


class StripDebugTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.bin_dir = self.root / "bin"
        self.bin_dir.mkdir()
        self.log = self.root / "stripped.log"

        _write_exe(
            self.bin_dir / "fake-strip",
            f'#!/bin/bash\nset -euo pipefail\n[ "$1" = "--strip-debug" ]\nprintf "%s\\n" "$2" >> "{self.log}"\n',
        )
        _write_exe(
            self.bin_dir / "fake-readelf",
            """#!/bin/bash
set -euo pipefail
f="${@: -1}"
if [[ "${f}" == *sea* ]]; then
    printf '  [ 1] .text PROGBITS\\n  [ 2] .note.node.sea NOTE\\n'
    # Emit many trailing lines so a broken `grep -q` pipe would trigger SIGPIPE.
    seq 1 4000
elif [[ "${f}" == *badelf* ]]; then
    echo "readelf: Error: corrupt ELF" >&2
    exit 1
else
    printf '  [ 1] .text PROGBITS\\n  [ 2] .debug_info PROGBITS\\n'
fi
""",
        )

    def _env(self, **extra: str) -> dict[str, str]:
        env = dict(os.environ)
        env["STRIP"] = str(self.bin_dir / "fake-strip")
        env["READELF"] = str(self.bin_dir / "fake-readelf")
        env.update(extra)
        return env

    def test_strips_regular_elf_skips_sea_excludes_non_elf_and_symlinks(self) -> None:
        tree = self.root / "tree"
        (tree / "excluded").mkdir(parents=True)
        normal = tree / "libfoo.so"
        sea = tree / "node-sea-app"
        excluded = tree / "excluded" / "libskip.so"
        text = tree / "README.txt"
        empty = tree / "empty"
        short = tree / "short"
        link = tree / "libfoo.so.1"

        for p in (normal, sea, excluded):
            p.write_bytes(b"\x7fELF" + b"\x00" * 60)
        text.write_text("XELF not an elf\n", encoding="utf-8")
        empty.write_bytes(b"")
        short.write_bytes(b"\x7fE")
        link.symlink_to(normal)

        proc = subprocess.run(
            [str(HELPER), "--exclude", "*/excluded/*", str(tree)],
            env=self._env(),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        stripped = self.log.read_text(encoding="utf-8").splitlines()
        self.assertEqual(stripped, [str(normal)])
        self.assertTrue(link.is_symlink())

    def test_missing_strip_or_readelf_fails_loudly(self) -> None:
        target = self.root / "x.so"
        target.write_bytes(b"\x7fELF\x00\x00")
        for var in ("STRIP", "READELF"):
            proc = subprocess.run(
                [str(HELPER), str(target)],
                env=self._env(**{var: "/nonexistent/tool"}),
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(proc.returncode, 0)

    def test_readelf_failure_aborts_without_stripping(self) -> None:
        bad = self.root / "badelf.so"
        bad.write_bytes(b"\x7fELF\x00\x00")
        proc = subprocess.run(
            [str(HELPER), str(bad)],
            env=self._env(),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertNotEqual(proc.returncode, 0)
        self.assertFalse(self.log.exists())

    def test_find_failure_aborts_loudly(self) -> None:
        tree = self.root / "find-fail"
        tree.mkdir()
        (tree / "libfoo.so").write_bytes(b"\x7fELF\x00\x00")
        fail_bin = self.root / "fail-find-bin"
        fail_bin.mkdir()
        _write_exe(fail_bin / "find", "#!/bin/bash\necho 'find: permission denied' >&2\nexit 1\n")
        env = self._env(PATH=f"{fail_bin}:{os.environ['PATH']}")
        proc = subprocess.run(
            [str(HELPER), str(tree)],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertNotEqual(proc.returncode, 0)
        self.assertFalse(self.log.exists())

    def test_cmp_failure_aborts_without_stripping(self) -> None:
        target = self.root / "unreadable.so"
        target.write_bytes(b"\x7fELF\x00\x00")
        fail_bin = self.root / "fail-cmp-bin"
        fail_bin.mkdir()
        _write_exe(fail_bin / "cmp", "#!/bin/bash\necho 'cmp: permission denied' >&2\nexit 2\n")
        env = self._env(PATH=f"{fail_bin}:{os.environ['PATH']}")
        proc = subprocess.run(
            [str(HELPER), str(target)],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("cmp failed", proc.stderr)
        self.assertFalse(self.log.exists())


if __name__ == "__main__":
    unittest.main()
