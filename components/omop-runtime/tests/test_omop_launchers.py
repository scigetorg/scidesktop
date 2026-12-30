#!/usr/bin/env python3
"""Unit and smoke tests for generic OMOP VRE UX launchers:

- omop-workshop-open (safe staging copy, umask 077, home-scoped flock, atomic
  renameat2(RENAME_NOREPLACE), concurrency across distinct XDG_CACHE_HOME,
  os.walk unreadable-subdir failure, FIFO WORKSHOP_VERSION safety, ancestor &
  nested symlink/traversal rejection, trainee work preservation, Hub paths/URLs)
- omop-hades-shell (OMOP_HADES_MODULE override & non-shadowed sciget catalog
  version resolution, strict bare-name rejection in sciget stub, Lmod fallback)
- omop-start-here & 40-omop-launchers.sh (dynamic SCIDESKTOP_*_URL filtering,
  staged START_HERE.md/README.md read-only + ancestor-symlink & FIFO rejection,
  SCIDESKTOP_APP_DIRS registration, .desktop discovery, download restriction)

Runs standalone via `python3 -m unittest` / `pytest`, inside `omop-runtime-test`
(`OMOP_LAUNCHERS_INSTALLED=1`), and in `image-smoke.sh omopdesktop`.
"""

from __future__ import annotations

import concurrent.futures
import configparser
import json
import os
from pathlib import Path
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

INSTALLED = os.environ.get("OMOP_LAUNCHERS_INSTALLED") == "1"
if INSTALLED:
    BIN_DIR = Path("/usr/local/bin")
    PREFLIGHT_HOOK = Path("/usr/local/bin/before-notebook.d/38-omop-launchers-preflight.sh")
    RUNTIME_HOOK = Path("/usr/local/bin/before-notebook.d/39-omop-runtime.sh")
    HOOK_PATH = Path("/usr/local/bin/before-notebook.d/40-omop-launchers.sh")
    APPS_DIR = Path("/etc/scidesktop/omop-apps.d")
    REPO_ROOT: Path | None = None
else:
    REPO_ROOT = Path(__file__).resolve().parents[3]
    ROOTFS = REPO_ROOT / "components/omop-runtime/rootfs"
    BIN_DIR = ROOTFS / "usr/local/bin"
    PREFLIGHT_HOOK = BIN_DIR / "before-notebook.d/38-omop-launchers-preflight.sh"
    RUNTIME_HOOK = BIN_DIR / "before-notebook.d/39-omop-runtime.sh"
    HOOK_PATH = BIN_DIR / "before-notebook.d/40-omop-launchers.sh"
    APPS_DIR = ROOTFS / "etc/scidesktop/omop-apps.d"

WORKSHOP_OPEN = BIN_DIR / "omop-workshop-open"
HADES_SHELL = BIN_DIR / "omop-hades-shell"
START_HERE = BIN_DIR / "omop-start-here"


def _run_py_cli(script: Path, args: list[str], env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    cmd = [str(script), *args] if INSTALLED else [sys.executable, "-I", str(script), *args]
    return subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=30)


def _run_sh_cli(script: Path, args: list[str], env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    cmd = [str(script), *args] if INSTALLED else ["bash", str(script), *args]
    return subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=30)


def _base_env(home: Path, extra: dict[str, str] | None = None) -> dict[str, str]:
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": str(home),
        "XDG_CACHE_HOME": str(home / ".cache"),
    }
    if extra:
        env.update(extra)
    return env


def _chmod_tree_ro(root: Path) -> None:
    for p in sorted(root.rglob("*"), reverse=True):
        if p.is_symlink():
            continue
        p.chmod(0o555 if p.is_dir() else 0o444)
    root.chmod(0o555)


def _chmod_tree_rw(root: Path) -> None:
    try:
        root.chmod(0o755)
    except OSError:
        pass
    for p in root.rglob("*"):
        if p.is_symlink():
            continue
        try:
            p.chmod(0o755 if p.is_dir() else 0o644)
        except OSError:
            pass


class WorkshopOpenTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="sdtest-omop-ws-"))
        self.home = self.tmp / "home"
        self.home.mkdir(mode=0o700)
        self.etl = self.tmp / "etl-source"
        self.src = self.etl / "workshop-cdm55"
        self.src.mkdir(parents=True)
        (self.src / "Start here.ipynb").write_text('{"cells": [], "nbformat": 4}\n', encoding="utf-8")
        (self.src / "WORKSHOP_VERSION").write_text("1.2.0\n", encoding="utf-8")
        sub = self.src / "sql"
        sub.mkdir()
        (sub / "query.sql").write_text("SELECT 1;\n", encoding="utf-8")
        script = sub / "run.sh"
        script.write_text("#!/bin/sh\necho ok\n", encoding="utf-8")
        script.chmod(0o755)

    def tearDown(self) -> None:
        _chmod_tree_rw(self.tmp)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_missing_share_fails_cleanly_without_creating_dest(self) -> None:
        missing = self.tmp / "does-not-exist"
        res = _run_py_cli(
            WORKSHOP_OPEN,
            ["--no-open"],
            _base_env(self.home, {"OMOP_WORKSHOP_SOURCE_DIR": str(missing)}),
        )
        self.assertEqual(res.returncode, 1)
        self.assertIn("not found", res.stderr.lower())
        self.assertIn("OMOP_WORKSHOP_SOURCE_DIR", res.stderr)
        self.assertNotIn("Traceback", res.stderr)
        self.assertFalse((self.home / "omop-workshop").exists())

    def test_unreadable_share_and_unreadable_nested_subdir_fail_closed(self) -> None:
        if os.geteuid() == 0:
            self.skipTest("root bypasses DAC 0000 permissions")

        # 1. Unreadable workshop root
        locked = self.tmp / "unreadable"
        locked.mkdir()
        locked.chmod(0o000)
        try:
            res = _run_py_cli(
                WORKSHOP_OPEN,
                ["--no-open"],
                _base_env(self.home, {"OMOP_WORKSHOP_SOURCE_DIR": str(locked)}),
            )
            self.assertEqual(res.returncode, 1)
            self.assertIn("not readable", res.stderr.lower())
            self.assertFalse((self.home / "omop-workshop").exists())
        finally:
            locked.chmod(0o755)

        # 2. Unreadable nested subdirectory must NOT publish a partial workshop
        nested = self.src / "sql" / "restricted"
        nested.mkdir()
        (nested / "secret.sql").write_text("SELECT 2;\n", encoding="utf-8")
        nested.chmod(0o000)
        try:
            res_sub = _run_py_cli(
                WORKSHOP_OPEN,
                ["--no-open"],
                _base_env(self.home, {"OMOP_WORKSHOP_SOURCE_DIR": str(self.src)}),
            )
            self.assertEqual(res_sub.returncode, 1)
            self.assertFalse((self.home / "omop-workshop").exists())
            leftovers = [p for p in self.home.iterdir() if p.name.startswith(".omop-workshop.tmp.")]
            self.assertEqual(leftovers, [])
        finally:
            nested.chmod(0o755)

    def test_unreadable_existing_workshop_returns_structured_error(self) -> None:
        if os.geteuid() == 0:
            self.skipTest("root bypasses DAC 0000 permissions")
        dest = self.home / "omop-workshop"
        dest.mkdir(mode=0o700)
        (dest / "Start here.ipynb").write_text("{}\n", encoding="utf-8")
        dest.chmod(0o000)
        try:
            env = _base_env(self.home, {"OMOP_WORKSHOP_SOURCE_DIR": str(self.src)})
            r_json = _run_py_cli(WORKSHOP_OPEN, ["--json"], env)
            self.assertEqual(r_json.returncode, 1)
            self.assertNotIn("Traceback", r_json.stderr)
            payload = json.loads(r_json.stdout)
            self.assertEqual(payload["status"], "error")
            self.assertIn("not readable", payload["message"].lower())

            r_txt = _run_py_cli(WORKSHOP_OPEN, ["--no-open"], env)
            self.assertEqual(r_txt.returncode, 1)
            self.assertNotIn("Traceback", r_txt.stderr)
            self.assertIn("not readable", r_txt.stderr.lower())
        finally:
            dest.chmod(0o700)

    def test_execute_only_ancestor_directory_succeeds(self) -> None:
        if os.geteuid() == 0:
            self.skipTest("root bypasses DAC 0111 permissions")
        parent = self.tmp / "exec-only"
        ws = parent / "workshop-cdm55"
        ws.mkdir(parents=True)
        (ws / "Start here.ipynb").write_text('{"cells": []}\n', encoding="utf-8")
        (ws / "START_HERE.md").write_text("# Exec-only Parent Guide\n", encoding="utf-8")
        (ws / "WORKSHOP_VERSION").write_text("1.5.0\n", encoding="utf-8")
        parent.chmod(0o111)
        try:
            env = _base_env(self.home, {"OMOP_WORKSHOP_SOURCE_DIR": str(ws)})
            r_ws = _run_py_cli(WORKSHOP_OPEN, ["--json"], env)
            self.assertEqual(r_ws.returncode, 0, r_ws.stderr)
            ws_data = json.loads(r_ws.stdout)
            self.assertTrue(ws_data["copied"])
            self.assertEqual(ws_data["local_version"], "1.5.0")

            r_sh = _run_py_cli(START_HERE, ["--json"], env)
            self.assertEqual(r_sh.returncode, 0, r_sh.stderr)
            sh_data = json.loads(r_sh.stdout)
            self.assertTrue(sh_data["workshop_source_available"])
            self.assertEqual(sh_data["start_here_doc"], str(ws / "START_HERE.md"))
        finally:
            parent.chmod(0o755)

    def test_first_copy_from_etl_dir_enforces_umask_077_and_ro_mount_compat(self) -> None:
        _chmod_tree_ro(self.etl)
        res = _run_py_cli(
            WORKSHOP_OPEN,
            ["--json"],
            _base_env(
                self.home,
                {
                    "OMOP_ETL_DATA_DIR": str(self.etl),
                    "JUPYTERHUB_SERVICE_PREFIX": "/user/trainee/",
                    "SCIDESKTOP_DISABLE_DOWNLOADS": "true",
                },
            ),
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        data = json.loads(res.stdout)
        self.assertTrue(data["copied"])
        self.assertEqual(data["local_version"], "1.2.0")
        self.assertEqual(data["staged_version"], "1.2.0")
        self.assertIsNone(data["version_warning"])
        self.assertTrue(data["downloads_disabled"])
        self.assertEqual(data["jupyter_path"], "/user/trainee/lab/tree/omop-workshop/Start%20here.ipynb")
        # Without a configured public origin, jupyter_url is None (no broken originless URL).
        self.assertIsNone(data["jupyter_url"])

        dest = self.home / "omop-workshop"
        self.assertTrue(dest.is_dir())
        for p in [dest, *dest.rglob("*")]:
            mode = stat.S_IMODE(os.lstat(p).st_mode)
            self.assertEqual(mode & 0o077, 0, f"{p} leaked group/other bits: {oct(mode)}")
            self.assertTrue(mode & 0o200, f"{p} should be user-writable: {oct(mode)}")
        self.assertEqual(stat.S_IMODE(os.lstat(dest / "sql" / "query.sql").st_mode), 0o600)
        # Shared home-scoped lock exists with mode 0600, and no staging temps remain.
        lock_file = self.home / ".omop-workshop.lock"
        self.assertTrue(lock_file.is_file())
        self.assertEqual(stat.S_IMODE(os.lstat(lock_file).st_mode), 0o600)
        leftovers = [p for p in self.home.iterdir() if p.name.startswith(".omop-workshop.tmp.")]
        self.assertEqual(leftovers, [])

    def test_existing_trainee_work_is_never_overwritten_and_stale_version_warns(self) -> None:
        dest = self.home / "omop-workshop"
        dest.mkdir(mode=0o700)
        nb = dest / "Start here.ipynb"
        nb.write_text('{"trainee": "custom work"}\n', encoding="utf-8")
        extra = dest / "my_analysis.ipynb"
        extra.write_text('{"keep": true}\n', encoding="utf-8")
        (dest / "WORKSHOP_VERSION").write_text("1.2.0\n", encoding="utf-8")
        (self.src / "WORKSHOP_VERSION").write_text("1.10.0\n", encoding="utf-8")

        before_stat = os.stat(nb)
        res = _run_py_cli(
            WORKSHOP_OPEN,
            ["--no-open"],
            _base_env(self.home, {"OMOP_WORKSHOP_SOURCE_DIR": str(self.src)}),
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("older than the staged workshop", res.stderr)
        self.assertIn("1.2.0", res.stderr)
        self.assertIn("1.10.0", res.stderr)
        self.assertNotIn("JupyterLab URL:", res.stdout)
        self.assertIn("JupyterLab path:", res.stdout)
        self.assertEqual(nb.read_text(encoding="utf-8"), '{"trainee": "custom work"}\n')
        self.assertEqual(extra.read_text(encoding="utf-8"), '{"keep": true}\n')
        self.assertEqual(os.stat(nb).st_ino, before_stat.st_ino)
        self.assertEqual(os.stat(nb).st_mtime_ns, before_stat.st_mtime_ns)
        self.assertFalse((dest / "sql").exists())

    def test_fifo_workshop_version_does_not_hang(self) -> None:
        dest = self.home / "omop-workshop"
        dest.mkdir(mode=0o700)
        (dest / "Start here.ipynb").write_text("{}\n", encoding="utf-8")
        os.mkfifo(dest / "WORKSHOP_VERSION")
        (self.src / "WORKSHOP_VERSION").unlink()
        os.mkfifo(self.src / "WORKSHOP_VERSION")

        res = _run_py_cli(
            WORKSHOP_OPEN,
            ["--json"],
            _base_env(self.home, {"OMOP_WORKSHOP_SOURCE_DIR": str(self.src)}),
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        data = json.loads(res.stdout)
        self.assertIsNone(data["local_version"])
        self.assertIsNone(data["staged_version"])
        self.assertIsNone(data["version_warning"])

    def test_newer_or_matching_local_version_emits_no_warning(self) -> None:
        dest = self.home / "omop-workshop"
        dest.mkdir(mode=0o700)
        (dest / "WORKSHOP_VERSION").write_text("2.0.0\n", encoding="utf-8")
        res = _run_py_cli(
            WORKSHOP_OPEN,
            ["--json"],
            _base_env(self.home, {"OMOP_WORKSHOP_SOURCE_DIR": str(self.src)}),
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        data = json.loads(res.stdout)
        self.assertFalse(data["copied"])
        self.assertIsNone(data["version_warning"])

    def test_existing_copy_still_opens_when_staged_share_missing(self) -> None:
        dest = self.home / "omop-workshop"
        dest.mkdir(mode=0o700)
        (dest / "Start here.ipynb").write_text("{}\n", encoding="utf-8")
        res = _run_py_cli(
            WORKSHOP_OPEN,
            ["--json"],
            _base_env(self.home, {"OMOP_WORKSHOP_SOURCE_DIR": str(self.tmp / "gone")}),
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        data = json.loads(res.stdout)
        self.assertEqual(data["status"], "ok")
        self.assertFalse(data["copied"])
        self.assertEqual(data["jupyter_path"], "/lab/tree/omop-workshop/Start%20here.ipynb")
        self.assertIsNone(data["jupyter_url"])

    def test_rejects_symlinks_ancestors_and_path_traversal_and_cleans_temp_dir(self) -> None:
        # 1. Path traversal in OMOP_WORKSHOP_SOURCE_DIR
        res_trav = _run_py_cli(
            WORKSHOP_OPEN,
            ["--no-open"],
            _base_env(self.home, {"OMOP_WORKSHOP_SOURCE_DIR": f"{self.src}/../workshop-cdm55"}),
        )
        self.assertEqual(res_trav.returncode, 1)
        self.assertIn("unsafe", res_trav.stderr.lower())

        # 2. Symlinked parent directory (ancestor symlink escape)
        parent_link = self.tmp / "etl-symlink"
        parent_link.symlink_to(self.etl)
        res_anc = _run_py_cli(
            WORKSHOP_OPEN,
            ["--no-open"],
            _base_env(self.home, {"OMOP_WORKSHOP_SOURCE_DIR": str(parent_link / "workshop-cdm55")}),
        )
        self.assertEqual(res_anc.returncode, 1)
        self.assertIn("symlink", res_anc.stderr.lower())
        self.assertFalse((self.home / "omop-workshop").exists())

        # 3. Symlinked workshop source root (including trailing slash)
        src_link = self.tmp / "ws-symlink"
        src_link.symlink_to(self.src)
        for variant in (str(src_link), f"{src_link}/"):
            res_root = _run_py_cli(
                WORKSHOP_OPEN,
                ["--no-open"],
                _base_env(self.home, {"OMOP_WORKSHOP_SOURCE_DIR": variant}),
            )
            self.assertEqual(res_root.returncode, 1)
            self.assertIn("symlink", res_root.stderr.lower())

        # 4. Symlinked file inside staged source
        (self.src / "escape.txt").symlink_to("/etc/hostname")
        res_inner = _run_py_cli(
            WORKSHOP_OPEN,
            ["--no-open"],
            _base_env(self.home, {"OMOP_WORKSHOP_SOURCE_DIR": str(self.src)}),
        )
        self.assertEqual(res_inner.returncode, 1)
        self.assertIn("symlink", res_inner.stderr.lower())
        self.assertFalse((self.home / "omop-workshop").exists())
        leftovers = [p for p in self.home.iterdir() if p.name.startswith(".omop-workshop.tmp.")]
        self.assertEqual(leftovers, [])
        (self.src / "escape.txt").unlink()

        # 5. Symlinked subdirectory inside staged source
        (self.src / "dir_escape").symlink_to("/etc")
        res_dir = _run_py_cli(
            WORKSHOP_OPEN,
            ["--no-open"],
            _base_env(self.home, {"OMOP_WORKSHOP_SOURCE_DIR": str(self.src)}),
        )
        self.assertEqual(res_dir.returncode, 1)
        self.assertIn("symlink", res_dir.stderr.lower())
        self.assertFalse((self.home / "omop-workshop").exists())
        (self.src / "dir_escape").unlink()

        # 6. Pre-existing symlink at ~/omop-workshop
        target_dir = self.tmp / "decoy"
        target_dir.mkdir()
        (self.home / "omop-workshop").symlink_to(target_dir)
        res_dest = _run_py_cli(
            WORKSHOP_OPEN,
            ["--no-open"],
            _base_env(self.home, {"OMOP_WORKSHOP_SOURCE_DIR": str(self.src)}),
        )
        self.assertEqual(res_dest.returncode, 1)
        self.assertIn("symlink", res_dest.stderr.lower())
        self.assertEqual(list(target_dir.iterdir()), [])

    def test_partial_temp_copy_cleanup_and_orphan_removal(self) -> None:
        orphan = self.home / ".omop-workshop.tmp.orphaned123"
        orphan.mkdir(mode=0o700)
        (orphan / "partial.txt").write_text("stale\n", encoding="utf-8")

        fifo = self.src / "sql" / "pipe.fifo"
        os.mkfifo(fifo)
        try:
            res_fail = _run_py_cli(
                WORKSHOP_OPEN,
                ["--no-open"],
                _base_env(self.home, {"OMOP_WORKSHOP_SOURCE_DIR": str(self.src)}),
            )
            self.assertEqual(res_fail.returncode, 1)
            self.assertFalse((self.home / "omop-workshop").exists())
            leftovers = [p for p in self.home.iterdir() if p.name.startswith(".omop-workshop.tmp.")]
            self.assertEqual(leftovers, [])
        finally:
            fifo.unlink()

        orphan2 = self.home / ".omop-workshop.tmp.orphaned456"
        orphan2.mkdir(mode=0o700)
        res_ok = _run_py_cli(
            WORKSHOP_OPEN,
            ["--json"],
            _base_env(self.home, {"OMOP_WORKSHOP_SOURCE_DIR": str(self.src)}),
        )
        self.assertEqual(res_ok.returncode, 0, res_ok.stderr)
        self.assertFalse(orphan2.exists())
        self.assertTrue((self.home / "omop-workshop" / "Start here.ipynb").is_file())

    def test_concurrent_launches_share_home_lock_across_distinct_cache_dirs(self) -> None:
        envs = [
            _base_env(
                self.home,
                {
                    "OMOP_WORKSHOP_SOURCE_DIR": str(self.src),
                    "XDG_CACHE_HOME": str(self.tmp / f"cache-{i}"),
                },
            )
            for i in range(6)
        ]
        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
            futs = [pool.submit(_run_py_cli, WORKSHOP_OPEN, ["--json"], env) for env in envs]
            results = [f.result() for f in futs]

        copied_count = 0
        for res in results:
            self.assertEqual(res.returncode, 0, res.stderr)
            payload = json.loads(res.stdout)
            self.assertEqual(payload["status"], "ok")
            if payload["copied"]:
                copied_count += 1
        self.assertEqual(copied_count, 1, "exactly one concurrent launch should perform the initial copy")
        leftovers = [p for p in self.home.iterdir() if p.name.startswith(".omop-workshop.tmp.")]
        self.assertEqual(leftovers, [])
        self.assertEqual(
            (self.home / "omop-workshop" / "sql" / "query.sql").read_text(encoding="utf-8"),
            "SELECT 1;\n",
        )

    def test_hub_prefixed_public_url_and_credential_rejection(self) -> None:
        res = _run_py_cli(
            WORKSHOP_OPEN,
            ["--no-open"],
            _base_env(
                self.home,
                {
                    "OMOP_WORKSHOP_SOURCE_DIR": str(self.src),
                    "JUPYTERHUB_SERVICE_PREFIX": "/jupyter/user/alice",
                    "JUPYTERHUB_PUBLIC_URL": "https://vre.example.org/ignored-path",
                },
            ),
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn(
            "JupyterLab URL:  https://vre.example.org/jupyter/user/alice/lab/tree/omop-workshop/Start%20here.ipynb",
            res.stdout,
        )

        # Credential-bearing public URL is rejected; --print-url falls back to Hub path
        # and human output does not claim a broken originless URL.
        res_bad = _run_py_cli(
            WORKSHOP_OPEN,
            ["--print-url"],
            _base_env(
                self.home,
                {
                    "OMOP_WORKSHOP_SOURCE_DIR": str(self.src),
                    "JUPYTERHUB_SERVICE_PREFIX": "/user/alice/",
                    "JUPYTERHUB_PUBLIC_URL": "https://user:secret@vre.example.org",
                },
            ),
        )
        self.assertEqual(res_bad.returncode, 0, res_bad.stderr)
        self.assertEqual(res_bad.stdout.strip(), "/user/alice/lab/tree/omop-workshop/Start%20here.ipynb")


class HadesShellTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="sdtest-omop-hades-"))
        self.home = self.tmp / "home"
        self.home.mkdir(mode=0o700)
        self.stub_bin = self.tmp / "bin"
        self.stub_bin.mkdir()

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _write_stub_lmod(self, available: list[str]) -> Path:
        avail_space = " ".join(available)
        r_bin = self.stub_bin / "R"
        r_bin.write_text("#!/bin/sh\nprintf 'HADES_R_OK mod=%s args=%s\\n' \"${LOADED_MOD:-}\" \"$*\"\n", encoding="utf-8")
        r_bin.chmod(0o755)
        lmod_init = self.tmp / "lmod_init.sh"
        lmod_init.write_text(
            f"""
module() {{
    if [ "$1" = "load" ]; then
        for avail in {avail_space}; do
            if [ "$2" = "$avail" ]; then
                export LOADED_MOD="$2"
                export PATH="{self.stub_bin}:$PATH"
                return 0
            fi
        done
        return 1
    fi
    return 1
}}
""",
            encoding="utf-8",
        )
        return lmod_init

    def _write_stub_sciget(self, catalog_json: list[dict]) -> Path:
        sciget = self.stub_bin / "sciget"
        payload = json.dumps(catalog_json)
        # Strictly mirrors real sciget exec: REJECTS bare names without `/`.
        sciget.write_text(
            f"""#!/bin/sh
if [ "$1" = "find" ]; then
    printf '%s\\n' '{payload}'
    exit 0
fi
if [ "$1" = "exec" ]; then
    shift
    cat=""
    while [ "$#" -gt 0 ]; do
        case "$1" in
            --catalog) cat="$2"; shift 2 ;;
            --) shift; break ;;
            *) break ;;
        esac
    done
    target="$1"
    cmd="$2"
    case "$target" in
        */*) ;;
        *) echo "sciget exec: bare container name '$target' is not supported" >&2; exit 1 ;;
    esac
    printf 'SCIGET_EXEC catalog=%s target=%s cmd=%s\\n' "$cat" "$target" "$cmd"
    exit 0
fi
exit 1
""",
            encoding="utf-8",
        )
        sciget.chmod(0o755)
        return sciget

    def test_no_hardcoded_version_or_rstudio_dependency(self) -> None:
        source = HADES_SHELL.read_text(encoding="utf-8")
        self.assertNotIn("1.23.0", source)
        self.assertNotIn("ohdsihades-rstudio", source)

    def test_lmod_default_and_override_and_fallback(self) -> None:
        lmod = self._write_stub_lmod(["ohdsihades", "ohdsihades/2.0.0"])
        base = _base_env(
            self.home,
            {
                "OMOP_HADES_BACKEND": "lmod",
                "OMOP_LMOD_INIT": str(lmod),
                "OMOP_LMOD_MODULEPATH_INIT": str(self.tmp / "none"),
            },
        )
        r1 = _run_sh_cli(HADES_SHELL, [], base)
        self.assertEqual(r1.returncode, 0, r1.stderr)
        self.assertIn("HADES_R_OK mod=ohdsihades", r1.stdout)

        r2 = _run_sh_cli(HADES_SHELL, [], {**base, "OMOP_HADES_MODULE": "ohdsihades/2.0.0"})
        self.assertEqual(r2.returncode, 0, r2.stderr)
        self.assertIn("HADES_R_OK mod=ohdsihades/2.0.0", r2.stdout)

        r3 = _run_sh_cli(HADES_SHELL, [], {**base, "OMOP_HADES_MODULE": "ohdsihades/9.9.9"})
        self.assertEqual(r3.returncode, 0, r3.stderr)
        self.assertIn("falling back to 'ohdsihades'", r3.stderr)
        self.assertIn("HADES_R_OK mod=ohdsihades", r3.stdout)

    def test_sciget_backend_resolves_versioned_non_shadowed_entry_and_never_passes_bare_name(self) -> None:
        catalog = [
            {"name": "ohdsihades/1.22.0", "tool": "ohdsihades", "catalog": "omop", "shadowed": False},
            {"name": "ohdsihades/2.1.0", "tool": "ohdsihades", "catalog": "omop", "shadowed": False},
            {"name": "ohdsihades/9.0.0", "tool": "ohdsihades", "catalog": "other", "shadowed": True},
            {"name": "ohdsihades/9.1.0", "tool": "ohdsihades", "catalog": "omop", "hidden": True},
        ]
        sciget = self._write_stub_sciget(catalog)
        base = _base_env(
            self.home,
            {
                "OMOP_HADES_BACKEND": "sciget",
                "OMOP_SCIGET_BIN": str(sciget),
            },
        )
        # 1. Default bare module resolves to newest non-shadowed/non-hidden tool/version
        r1 = _run_sh_cli(HADES_SHELL, [], base)
        self.assertEqual(r1.returncode, 0, r1.stderr)
        self.assertIn("SCIGET_EXEC catalog=omop target=ohdsihades/2.1.0 cmd=R", r1.stdout)

        # 2. Explicit version override picks the requested catalog entry
        r2 = _run_sh_cli(HADES_SHELL, [], {**base, "OMOP_HADES_MODULE": "ohdsihades/1.22.0"})
        self.assertEqual(r2.returncode, 0, r2.stderr)
        self.assertIn("SCIGET_EXEC catalog=omop target=ohdsihades/1.22.0 cmd=R", r2.stdout)

        # 3. Missing version override falls back cleanly to newest available tool/version
        r3 = _run_sh_cli(HADES_SHELL, [], {**base, "OMOP_HADES_MODULE": "ohdsihades/9.9.9"})
        self.assertEqual(r3.returncode, 0, r3.stderr)
        self.assertIn("falling back to 'ohdsihades/2.1.0'", r3.stderr)
        self.assertIn("SCIGET_EXEC catalog=omop target=ohdsihades/2.1.0 cmd=R", r3.stdout)

        # 4. Empty catalog fails closed without ever invoking sciget exec with a bare name
        empty_sciget = self._write_stub_sciget([])
        r4 = _run_sh_cli(
            HADES_SHELL,
            [],
            _base_env(self.home, {"OMOP_HADES_BACKEND": "sciget", "OMOP_SCIGET_BIN": str(empty_sciget)}),
        )
        self.assertEqual(r4.returncode, 1)
        self.assertNotIn("bare container name", r4.stderr)

    def test_rejects_invalid_module_name_and_reports_missing_backends(self) -> None:
        for bad in ("ohdsihades;id", "../evil", "-flag", "ohdsi hades"):
            res = _run_sh_cli(
                HADES_SHELL,
                [],
                _base_env(self.home, {"OMOP_HADES_MODULE": bad}),
            )
            self.assertEqual(res.returncode, 2, f"expected rc=2 for {bad!r}")
            self.assertIn("invalid OMOP_HADES_MODULE", res.stderr)

        res_missing = _run_sh_cli(
            HADES_SHELL,
            [],
            _base_env(
                self.home,
                {
                    "OMOP_LMOD_INIT": str(self.tmp / "no-lmod"),
                    "OMOP_LMOD_MODULEPATH_INIT": str(self.tmp / "no-mp"),
                    "OMOP_SCIGET_BIN": str(self.tmp / "no-sciget"),
                },
            ),
        )
        self.assertEqual(res_missing.returncode, 1)
        self.assertIn("could not start", res_missing.stderr)


class StartHereAndLaunchersTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="sdtest-omop-start-"))
        self.home = self.tmp / "home"
        self.home.mkdir(mode=0o700)
        self.etl = self.tmp / "etl-source"
        self.ws = self.etl / "workshop-cdm55"
        self.ws.mkdir(parents=True)

    def tearDown(self) -> None:
        _chmod_tree_rw(self.tmp)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_dynamic_url_filtering_and_zero_hardcoded_hostnames(self) -> None:
        for path in (WORKSHOP_OPEN, HADES_SHELL, START_HERE, PREFLIGHT_HOOK, HOOK_PATH):
            text = path.read_text(encoding="utf-8")
            self.assertNotRegex(text, r"https?://[A-Za-z0-9.-]+\.[A-Za-z]{2,}", f"hardcoded URL in {path}")

        r_empty = _run_py_cli(
            START_HERE,
            ["--json"],
            _base_env(self.home, {"OMOP_ETL_DATA_DIR": str(self.etl)}),
        )
        self.assertEqual(r_empty.returncode, 0, r_empty.stderr)
        d_empty = json.loads(r_empty.stdout)
        self.assertEqual(d_empty["services"], [])
        self.assertIsNone(d_empty["start_here_doc"])
        self.assertFalse(d_empty["downloads_disabled"])

        env = _base_env(
            self.home,
            {
                "OMOP_ETL_DATA_DIR": str(self.etl),
                "SCIDESKTOP_ATLAS_URL": "https://atlas.example.org/atlas?token=leak#frag",
                "SCIDESKTOP_SHINY_URL": "https://shiny.example.org:8443/app",
                "SCIDESKTOP_ARES_URL": "https://user:pass@ares.example.org",
                "SCIDESKTOP_HECATE_URL": "javascript:alert(1)",
                "SCIDESKTOP_DISABLE_DOWNLOADS": "true",
            },
        )
        r_sub = _run_py_cli(START_HERE, ["--json"], env)
        self.assertEqual(r_sub.returncode, 0, r_sub.stderr)
        d_sub = json.loads(r_sub.stdout)
        self.assertEqual(
            d_sub["services"],
            [
                {
                    "env": "SCIDESKTOP_ATLAS_URL",
                    "id": "atlas",
                    "title": "ATLAS 3",
                    "url": "https://atlas.example.org/atlas",
                },
                {
                    "env": "SCIDESKTOP_SHINY_URL",
                    "id": "ohdsi-shiny",
                    "title": "OHDSI Shiny",
                    "url": "https://shiny.example.org:8443/app",
                },
            ],
        )
        self.assertNotIn("leak", r_sub.stdout)
        self.assertNotIn("pass", r_sub.stdout)
        self.assertTrue(d_sub["downloads_disabled"])

    def test_staged_start_here_doc_rejects_leaf_symlink_ancestor_symlink_and_fifo(self) -> None:
        doc = self.ws / "START_HERE.md"
        doc.write_text("# Staged OMOP Guide\nFollow the session checklist.\n", encoding="utf-8")
        _chmod_tree_ro(self.etl)

        env = _base_env(
            self.home,
            {
                "OMOP_ETL_DATA_DIR": str(self.etl),
                "SCIDESKTOP_DISABLE_DOWNLOADS": "true",
            },
        )
        r_txt = _run_py_cli(START_HERE, [], env)
        self.assertEqual(r_txt.returncode, 0, r_txt.stderr)
        self.assertIn("Staged OMOP Guide", r_txt.stdout)
        self.assertIn("downloads are disabled", r_txt.stdout.lower())

        # Ancestor symlink escape is rejected fail-closed.
        etl_link = self.tmp / "etl-link"
        etl_link.symlink_to(self.etl)
        r_anc = _run_py_cli(
            START_HERE,
            ["--json"],
            _base_env(
                self.home,
                {
                    "OMOP_ETL_DATA_DIR": str(etl_link),
                    "OMOP_START_HERE_FILE": str(etl_link / "workshop-cdm55" / "START_HERE.md"),
                },
            ),
        )
        self.assertEqual(r_anc.returncode, 0, r_anc.stderr)
        d_anc = json.loads(r_anc.stdout)
        self.assertIsNone(d_anc["start_here_doc"])
        self.assertFalse(d_anc["workshop_source_available"])

        # Leaf symlink is ignored fail-closed.
        _chmod_tree_rw(self.etl)
        doc.unlink()
        doc.symlink_to("/etc/hostname")
        r_sym = _run_py_cli(START_HERE, ["--json"], env)
        self.assertEqual(r_sym.returncode, 0, r_sym.stderr)
        self.assertIsNone(json.loads(r_sym.stdout)["start_here_doc"])

        # FIFO named START_HERE.md does not hang and is ignored.
        doc.unlink()
        os.mkfifo(doc)
        r_fifo = _run_py_cli(START_HERE, ["--json"], env)
        self.assertEqual(r_fifo.returncode, 0, r_fifo.stderr)
        self.assertIsNone(json.loads(r_fifo.stdout)["start_here_doc"])

    def test_startup_hook_registers_app_dirs_rejects_ancestor_symlink_and_preserves_downloads(self) -> None:
        (self.ws / "README.md").write_text("# Workshop README\n", encoding="utf-8")
        cmd = (
            f"OMOP_APPS_DIR='{APPS_DIR}' "
            f"OMOP_ETL_DATA_DIR='{self.etl}' "
            f"SCIDESKTOP_APP_DIRS='/opt/sciget/applications:/etc/scidesktop/eessi-apps.d' "
            f"SCIDESKTOP_DISABLE_DOWNLOADS='true' "
            f"bash -c '. \"{HOOK_PATH}\"; . \"{HOOK_PATH}\"; "
            f"printf \"%s|%s|%s\" \"${{SCIDESKTOP_APP_DIRS}}\" \"${{OMOP_START_HERE_FILE:-}}\" \"${{SCIDESKTOP_DISABLE_DOWNLOADS}}\"'"
        )
        res = subprocess.run(["bash", "-c", cmd], capture_output=True, text=True, timeout=15)
        self.assertEqual(res.returncode, 0, res.stderr)
        app_dirs, start_file, dl = res.stdout.split("|")
        self.assertEqual(
            app_dirs,
            f"/opt/sciget/applications:/etc/scidesktop/eessi-apps.d:{APPS_DIR}",
        )
        self.assertEqual(start_file, str(self.ws / "README.md"))
        self.assertEqual(dl, "true")

        # Symlinked ancestor dir is NOT exported into OMOP_START_HERE_FILE.
        etl_link = self.tmp / "etl-link"
        etl_link.symlink_to(self.etl)
        cmd_sym = (
            f"OMOP_APPS_DIR='{APPS_DIR}' "
            f"OMOP_ETL_DATA_DIR='{etl_link}' "
            f"bash -c '. \"{HOOK_PATH}\"; printf \"%s\" \"${{OMOP_START_HERE_FILE:-}}\"'"
        )
        res_sym = subprocess.run(["bash", "-c", cmd_sym], capture_output=True, text=True, timeout=15)
        self.assertEqual(res_sym.returncode, 0, res_sym.stderr)
        self.assertEqual(res_sym.stdout, "")

    def test_preflight_runtime_and_launchers_hooks_reject_symlink_before_canonicalization(self) -> None:
        (self.ws / "START_HERE.md").write_text("# Staged Guide\n", encoding="utf-8")
        etl_link = self.tmp / "etl-symlink"
        etl_link.symlink_to(self.etl)

        # Verify lexicographic startup ordering: 38-omop-launchers-preflight.sh < 39-omop-runtime.sh < 40-omop-launchers.sh
        self.assertLess(PREFLIGHT_HOOK.name, RUNTIME_HOOK.name)
        self.assertLess(RUNTIME_HOOK.name, HOOK_PATH.name)

        # 1. Symlinked OMOP_ETL_DATA_DIR is rejected by preflight BEFORE 39-omop-runtime.sh canonicalizes it.
        run_chain = (
            f'. "{PREFLIGHT_HOOK}"; . "{RUNTIME_HOOK}"; . "{HOOK_PATH}"; '
            'printf "%s|%s|%s|%s" "${OMOP_ETL_DATA_DIR:-}" "${OMOP_START_HERE_FILE:-}" '
            '"${_OMOP_ETL_REJECTED:-}" "${_OMOP_WORKSHOP_REJECTED:-}"'
        )
        res_link = subprocess.run(
            ["bash", "-c", run_chain],
            env=_base_env(
                self.home,
                {
                    "OMOP_APPS_DIR": str(APPS_DIR),
                    "OMOP_REQUIRE_RO_MOUNTS": "0",
                    "OMOP_ETL_DATA_DIR": str(etl_link),
                },
            ),
            capture_output=True,
            text=True,
            timeout=15,
        )
        self.assertEqual(res_link.returncode, 0, res_link.stderr)
        etl_out, start_out, f1, f2 = res_link.stdout.split("|")
        self.assertEqual(etl_out, "", "symlinked OMOP_ETL_DATA_DIR must not be canonicalized to real path")
        self.assertEqual(start_out, "", "OMOP_START_HERE_FILE must remain unset when ETL dir was symlinked")
        self.assertEqual((f1, f2), ("", ""), "internal preflight handoff flags must be unset")

        # 2. /proc/self/root/sys magic symlink is also rejected before 39-omop-runtime.sh canonicalizes it to /sys.
        if Path("/proc/self/root/sys").exists():
            res_proc = subprocess.run(
                ["bash", "-c", run_chain],
                env=_base_env(
                    self.home,
                    {
                        "OMOP_APPS_DIR": str(APPS_DIR),
                        "OMOP_REQUIRE_RO_MOUNTS": "0",
                        "OMOP_ETL_DATA_DIR": "/proc/self/root/sys",
                    },
                ),
                capture_output=True,
                text=True,
                timeout=15,
            )
            self.assertEqual(res_proc.returncode, 0, res_proc.stderr)
            self.assertEqual(res_proc.stdout.split("|")[0], "")

        # 3. Real non-symlink OMOP_ETL_DATA_DIR passes all 3 hooks cleanly.
        res_ok = subprocess.run(
            ["bash", "-c", run_chain],
            env=_base_env(
                self.home,
                {
                    "OMOP_APPS_DIR": str(APPS_DIR),
                    "OMOP_REQUIRE_RO_MOUNTS": "0",
                    "OMOP_ETL_DATA_DIR": str(self.etl),
                },
            ),
            capture_output=True,
            text=True,
            timeout=15,
        )
        self.assertEqual(res_ok.returncode, 0, res_ok.stderr)
        etl_ok, start_ok, f1_ok, f2_ok = res_ok.stdout.split("|")
        self.assertEqual(etl_ok, str(self.etl))
        self.assertEqual(start_ok, str(self.ws / "START_HERE.md"))
        self.assertEqual((f1_ok, f2_ok), ("", ""))

    def test_preflight_blocks_hook39_default_etl_rediscovery_and_scrubs_bindpath(self) -> None:
        (self.ws / "START_HERE.md").write_text("# Staged Guide\n", encoding="utf-8")
        vocab = self.tmp / "vocab"
        vocab.mkdir()
        default_etl_link = self.tmp / "default-etl-link"
        default_etl_link.symlink_to(self.etl)

        # Verify hook 38 hardcodes /omop/etl-data (no runtime env override).
        self.assertNotIn("OMOP_DEFAULT_ETL_MOUNT", PREFLIGHT_HOOK.read_text(encoding="utf-8"))

        # Substitute /omop/etl-data in temporary copies of BOTH hooks 38 and 39.
        patched_hook38 = self.tmp / "38-omop-launchers-preflight-test.sh"
        patched_hook38.write_text(
            PREFLIGHT_HOOK.read_text(encoding="utf-8").replace("/omop/etl-data", str(default_etl_link)),
            encoding="utf-8",
        )
        patched_hook39 = self.tmp / "39-omop-runtime-test.sh"
        patched_hook39.write_text(
            RUNTIME_HOOK.read_text(encoding="utf-8").replace("/omop/etl-data", str(default_etl_link)),
            encoding="utf-8",
        )

        run_chain = (
            f'. "{patched_hook38}"; . "{patched_hook39}"; . "{HOOK_PATH}"; '
            'printf "%s|%s|%s|%s" "${OMOP_ETL_DATA_DIR:-}" "${APPTAINERENV_OMOP_ETL_DATA_DIR:-}" '
            '"${OMOP_START_HERE_FILE:-}" "${APPTAINER_BINDPATH:-}"'
        )

        # Case A: OMOP_ETL_DATA_DIR unset, default ETL mount itself is a symlink.
        res_def = subprocess.run(
            ["bash", "-c", run_chain],
            env=_base_env(
                self.home,
                {
                    "_SCIDESKTOP_BINDPATH_AUTO": "1",
                    "OMOP_APPS_DIR": str(APPS_DIR),
                    "OMOP_REQUIRE_RO_MOUNTS": "0",
                    "OMOP_VOCAB_DIR": str(vocab),
                },
            ),
            capture_output=True,
            text=True,
            timeout=15,
        )
        self.assertEqual(res_def.returncode, 0, res_def.stderr)
        etl_a, aenv_a, start_a, bind_a = res_def.stdout.split("|")
        self.assertEqual(etl_a, "")
        self.assertEqual(aenv_a, "")
        self.assertEqual(start_a, "")
        self.assertNotIn(str(self.etl), bind_a)
        self.assertNotIn(str(default_etl_link), bind_a)
        self.assertIn(f"{vocab}:{vocab}:ro", bind_a)

        # Case B: Explicit symlinked OMOP_ETL_DATA_DIR rejected while a REAL default ETL mount exists.
        real_default_etl = self.tmp / "real-default-etl"
        real_default_etl.mkdir()
        patched_hook38_real = self.tmp / "38-omop-launchers-preflight-real.sh"
        patched_hook38_real.write_text(
            PREFLIGHT_HOOK.read_text(encoding="utf-8").replace("/omop/etl-data", str(real_default_etl)),
            encoding="utf-8",
        )
        patched_hook39_real = self.tmp / "39-omop-runtime-real.sh"
        patched_hook39_real.write_text(
            RUNTIME_HOOK.read_text(encoding="utf-8").replace("/omop/etl-data", str(real_default_etl)),
            encoding="utf-8",
        )
        run_chain_b = (
            f'. "{patched_hook38_real}"; . "{patched_hook39_real}"; . "{HOOK_PATH}"; '
            'printf "%s|%s|%s|%s" "${OMOP_ETL_DATA_DIR:-}" "${APPTAINERENV_OMOP_ETL_DATA_DIR:-}" '
            '"${OMOP_START_HERE_FILE:-}" "${APPTAINER_BINDPATH:-}"'
        )
        res_exp = subprocess.run(
            ["bash", "-c", run_chain_b],
            env=_base_env(
                self.home,
                {
                    "_SCIDESKTOP_BINDPATH_AUTO": "1",
                    "OMOP_APPS_DIR": str(APPS_DIR),
                    "OMOP_REQUIRE_RO_MOUNTS": "0",
                    "OMOP_VOCAB_DIR": str(vocab),
                    "OMOP_ETL_DATA_DIR": str(default_etl_link),
                },
            ),
            capture_output=True,
            text=True,
            timeout=15,
        )
        self.assertEqual(res_exp.returncode, 0, res_exp.stderr)
        etl_b, aenv_b, start_b, bind_b = res_exp.stdout.split("|")
        self.assertEqual(etl_b, "")
        self.assertEqual(aenv_b, "")
        self.assertEqual(start_b, "")
        self.assertNotIn(str(real_default_etl), bind_b)
        self.assertNotIn(str(self.etl), bind_b)
        self.assertIn(f"{vocab}:{vocab}:ro", bind_b)

        # Case C: Rejected ETL symlink resolves to OMOP_VOCAB_DIR -> vocab bind MUST be preserved.
        etl_to_vocab = self.tmp / "etl-to-vocab-link"
        etl_to_vocab.symlink_to(vocab)
        res_vocab = subprocess.run(
            ["bash", "-c", run_chain_b],
            env=_base_env(
                self.home,
                {
                    "_SCIDESKTOP_BINDPATH_AUTO": "1",
                    "OMOP_APPS_DIR": str(APPS_DIR),
                    "OMOP_REQUIRE_RO_MOUNTS": "0",
                    "OMOP_VOCAB_DIR": str(vocab),
                    "OMOP_ETL_DATA_DIR": str(etl_to_vocab),
                },
            ),
            capture_output=True,
            text=True,
            timeout=15,
        )
        self.assertEqual(res_vocab.returncode, 0, res_vocab.stderr)
        etl_c, aenv_c, _, bind_c = res_vocab.stdout.split("|")
        self.assertEqual(etl_c, "")
        self.assertEqual(aenv_c, "")
        self.assertIn(f"{vocab}:{vocab}:ro", bind_c)

        # Case D: Pre-existing shorthand bind upgraded by hook 39 to `:ro` MUST be preserved.
        res_pre = subprocess.run(
            ["bash", "-c", run_chain_b],
            env=_base_env(
                self.home,
                {
                    "_SCIDESKTOP_BINDPATH_AUTO": "1",
                    "APPTAINER_BINDPATH": f"{real_default_etl},{vocab}",
                    "OMOP_APPS_DIR": str(APPS_DIR),
                    "OMOP_REQUIRE_RO_MOUNTS": "0",
                    "OMOP_VOCAB_DIR": str(vocab),
                    "OMOP_ETL_DATA_DIR": str(default_etl_link),
                },
            ),
            capture_output=True,
            text=True,
            timeout=15,
        )
        self.assertEqual(res_pre.returncode, 0, res_pre.stderr)
        etl_d, _, _, bind_d = res_pre.stdout.split("|")
        self.assertEqual(etl_d, "")
        self.assertIn(f"{real_default_etl}:{real_default_etl}:ro", bind_d)
        self.assertIn(f"{vocab}:{vocab}:ro", bind_d)

        # Case E: Rejected ETL symlink resolves to PGSSLROOTCERT -> PG cert bind MUST be preserved.
        pg_cert = self.tmp / "root.crt"
        pg_cert.write_text("-----BEGIN CERTIFICATE-----\nTEST\n-----END CERTIFICATE-----\n", encoding="utf-8")
        etl_to_cert = self.tmp / "etl-to-pgcert-link"
        etl_to_cert.symlink_to(pg_cert)
        res_pg = subprocess.run(
            ["bash", "-c", run_chain_b],
            env=_base_env(
                self.home,
                {
                    "_SCIDESKTOP_BINDPATH_AUTO": "1",
                    "OMOP_APPS_DIR": str(APPS_DIR),
                    "OMOP_REQUIRE_RO_MOUNTS": "0",
                    "PGHOST": "db.internal",
                    "PGSSLROOTCERT": str(pg_cert),
                    "OMOP_ETL_DATA_DIR": str(etl_to_cert),
                },
            ),
            capture_output=True,
            text=True,
            timeout=15,
        )
        self.assertEqual(res_pg.returncode, 0, res_pg.stderr)
        etl_e, aenv_e, _, bind_e = res_pg.stdout.split("|")
        self.assertEqual(etl_e, "")
        self.assertEqual(aenv_e, "")
        self.assertIn(f"{pg_cert}:{pg_cert}:ro", bind_e)

    def test_rejected_workshop_source_does_not_fall_back_to_etl_workshop(self) -> None:
        # Valid distinct ETL workshop exists, while OMOP_WORKSHOP_SOURCE_DIR is a symlink.
        (self.ws / "Start here.ipynb").write_text('{"from": "etl"}\n', encoding="utf-8")
        (self.ws / "START_HERE.md").write_text("# ETL Fallback Guide\n", encoding="utf-8")
        other_ws = self.tmp / "other-ws"
        other_ws.mkdir()
        (other_ws / "Start here.ipynb").write_text('{"from": "other"}\n', encoding="utf-8")
        (other_ws / "START_HERE.md").write_text("# Other Guide\n", encoding="utf-8")
        ws_symlink = self.tmp / "ws-link"
        ws_symlink.symlink_to(other_ws)

        run_chain = (
            f'. "{PREFLIGHT_HOOK}"; . "{RUNTIME_HOOK}"; . "{HOOK_PATH}"; '
            'printf "%s|%s|%s|%s" "${OMOP_ETL_DATA_DIR:-}" "${OMOP_WORKSHOP_SOURCE_DIR:-}" '
            '"${OMOP_WORKSHOP_SOURCE_REJECTED:-}" "${OMOP_START_HERE_FILE:-}"'
        )
        res = subprocess.run(
            ["bash", "-c", run_chain],
            env=_base_env(
                self.home,
                {
                    "OMOP_APPS_DIR": str(APPS_DIR),
                    "OMOP_REQUIRE_RO_MOUNTS": "0",
                    "OMOP_ETL_DATA_DIR": str(self.etl),
                    "OMOP_WORKSHOP_SOURCE_DIR": str(ws_symlink),
                },
            ),
            capture_output=True,
            text=True,
            timeout=15,
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        etl_val, ws_val, ws_rej, start_val = res.stdout.split("|")
        self.assertEqual(etl_val, str(self.etl))
        self.assertEqual(ws_val, "")
        self.assertEqual(ws_rej, "1")
        self.assertEqual(start_val, "")

        # Post-startup session environment: both launchers MUST fail closed without falling back.
        session_env = _base_env(
            self.home,
            {
                "OMOP_ETL_DATA_DIR": etl_val,
                "OMOP_WORKSHOP_SOURCE_REJECTED": ws_rej,
            },
        )
        r_ws = _run_py_cli(WORKSHOP_OPEN, ["--json"], session_env)
        self.assertEqual(r_ws.returncode, 1)
        ws_payload = json.loads(r_ws.stdout)
        self.assertEqual(ws_payload["status"], "rejected")
        self.assertFalse((self.home / "omop-workshop").exists())

        r_sh = _run_py_cli(START_HERE, ["--json"], session_env)
        self.assertEqual(r_sh.returncode, 1)
        sh_payload = json.loads(r_sh.stdout)
        self.assertTrue(sh_payload["workshop_source_rejected"])
        self.assertFalse(sh_payload["workshop_source_available"])
        self.assertIsNone(sh_payload["start_here_doc"])
        self.assertIsNotNone(sh_payload["error"])

        # Hook 38 -> 39 -> 40 must also reject trailing/leading whitespace on a valid path.
        res_ws_space = subprocess.run(
            ["bash", "-c", run_chain],
            env=_base_env(
                self.home,
                {
                    "OMOP_APPS_DIR": str(APPS_DIR),
                    "OMOP_REQUIRE_RO_MOUNTS": "0",
                    "OMOP_ETL_DATA_DIR": str(self.etl),
                    "OMOP_WORKSHOP_SOURCE_DIR": f"{other_ws} ",
                },
            ),
            capture_output=True,
            text=True,
            timeout=15,
        )
        self.assertEqual(res_ws_space.returncode, 0, res_ws_space.stderr)
        _, ws_sp_val, ws_sp_rej, start_sp_val = res_ws_space.stdout.split("|")
        self.assertEqual(ws_sp_val, "")
        self.assertEqual(ws_sp_rej, "1")
        self.assertEqual(start_sp_val, "")

        # Symlinked or whitespace/newline-tainted OMOP_WORKSHOP_SOURCE_DIR overrides
        # MUST NOT clear rejection or fall back to ETL guide.
        for bad_override_env in (
            {**session_env, "OMOP_WORKSHOP_SOURCE_DIR": str(ws_symlink)},
            _base_env(self.home, {"OMOP_ETL_DATA_DIR": etl_val, "OMOP_WORKSHOP_SOURCE_DIR": str(ws_symlink)}),
            {**session_env, "OMOP_WORKSHOP_SOURCE_DIR": f"{other_ws}\n"},
            _base_env(self.home, {"OMOP_ETL_DATA_DIR": etl_val, "OMOP_WORKSHOP_SOURCE_DIR": f"{other_ws}\n"}),
            {**session_env, "OMOP_WORKSHOP_SOURCE_DIR": f" {other_ws}"},
        ):
            r_sh_bad = _run_py_cli(START_HERE, ["--json"], bad_override_env)
            self.assertEqual(r_sh_bad.returncode, 1)
            bad_payload = json.loads(r_sh_bad.stdout)
            self.assertTrue(bad_payload["workshop_source_rejected"])
            self.assertFalse(bad_payload["workshop_source_available"])
            self.assertIsNone(bad_payload["start_here_doc"])
            self.assertIsNotNone(bad_payload["error"])

        r_ws_nl = _run_py_cli(
            WORKSHOP_OPEN,
            ["--json"],
            {**session_env, "OMOP_WORKSHOP_SOURCE_DIR": f"{other_ws}\n"},
        )
        self.assertEqual(r_ws_nl.returncode, 1)
        self.assertEqual(json.loads(r_ws_nl.stdout)["status"], "invalid_source")
        self.assertFalse((self.home / "omop-workshop").exists())

        # Explicit valid CLI override of OMOP_WORKSHOP_SOURCE_DIR clears the block and succeeds.
        override_env = {**session_env, "OMOP_WORKSHOP_SOURCE_DIR": str(other_ws)}
        r_ws_ok = _run_py_cli(WORKSHOP_OPEN, ["--json"], override_env)
        self.assertEqual(r_ws_ok.returncode, 0, r_ws_ok.stderr)
        self.assertEqual(
            (self.home / "omop-workshop" / "Start here.ipynb").read_text(encoding="utf-8"),
            '{"from": "other"}\n',
        )
        r_sh_ok = _run_py_cli(START_HERE, ["--json"], override_env)
        self.assertEqual(r_sh_ok.returncode, 0, r_sh_ok.stderr)
        self.assertEqual(json.loads(r_sh_ok.stdout)["start_here_doc"], str(other_ws / "START_HERE.md"))

    def test_desktop_entries_valid_and_discoverable_by_applications_browser(self) -> None:
        expected = {
            "omop-workshop.desktop": ("OMOP Workshop", "/usr/local/bin/omop-workshop-open"),
            "omop-hades-shell.desktop": ("HADES R Terminal", "/usr/local/bin/omop-hades-shell"),
            "omop-start-here.desktop": ("OMOP Start Here", "/usr/local/bin/omop-start-here"),
        }
        found_files = {p.name for p in APPS_DIR.glob("*.desktop")}
        self.assertEqual(found_files, set(expected))

        for filename, (name, exe) in expected.items():
            cfg = configparser.ConfigParser(interpolation=None, strict=False)
            cfg.read(APPS_DIR / filename, encoding="utf-8")
            de = cfg["Desktop Entry"]
            self.assertEqual(de["Type"], "Application")
            self.assertEqual(de["Name"], name)
            self.assertTrue(de.getboolean("Terminal"))
            argv = shlex.split(de["Exec"])
            self.assertEqual(argv[0], exe)

        if REPO_ROOT is not None:
            apps_mod_dir = REPO_ROOT / "components/selkies/rootfs/opt/scidesktop"
            sys.path.insert(0, str(apps_mod_dir))
            try:
                import scidesktop_apps

                with patch.dict(os.environ, {"SCIDESKTOP_APP_DIRS": str(APPS_DIR)}):
                    data, commands = scidesktop_apps.applications(include_catalog=False)
                names = {app["name"] for app in data["apps"]}
                self.assertEqual(names, {"OMOP Workshop", "HADES R Terminal", "OMOP Start Here"})
                for app in data["apps"]:
                    action = app["variants"][0]["actions"][0]
                    self.assertEqual(action["label"], "Terminal")
                    argv = commands[action["id"]]
                    self.assertEqual(argv[:3], ["xfce4-terminal", "--disable-server", "-x"])
            finally:
                if str(apps_mod_dir) in sys.path:
                    sys.path.remove(str(apps_mod_dir))


if __name__ == "__main__":
    unittest.main()
