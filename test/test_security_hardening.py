#!/usr/bin/env python3
"""Unit tests for security and resilience hardening across stack helpers."""

import ast
import errno
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import types
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
STARTUP_OPT = ROOT / "components/startup/rootfs/opt/scidesktop"


class TabularViewerAuthTests(unittest.TestCase):
    def test_generated_handlers_enforce_contents_read_authorization_and_hide_exception(self):
        auth_calls = []

        def fake_authorized(*, action, resource):
            def decorator(fn):
                fn._auth_spec = (action, resource)
                auth_calls.append((action, resource))
                return fn

            return decorator

        class FakeAPIHandler:
            pass

        fake_modules = {
            "tornado": types.SimpleNamespace(web=types.SimpleNamespace(authenticated=lambda fn: fn)),
            "jupyter_server": types.ModuleType("jupyter_server"),
            "jupyter_server.auth": types.ModuleType("jupyter_server.auth"),
            "jupyter_server.auth.decorator": types.SimpleNamespace(authorized=fake_authorized),
            "jupyter_server.base": types.ModuleType("jupyter_server.base"),
            "jupyter_server.base.handlers": types.SimpleNamespace(APIHandler=FakeAPIHandler),
            "jupyter_server.utils": types.SimpleNamespace(url_path_join=lambda *p: "/".join(p)),
        }
        spec = importlib.util.spec_from_file_location(
            "scidesktop_tabular_viewer_test",
            ROOT / "components/jupyterlab-tabular-viewer/scidesktop_tabular_viewer.py",
        )
        mod = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, fake_modules):
            spec.loader.exec_module(mod)
            for _route, (method, upstream) in mod.ROUTES.items():
                cls = mod.handler(method, upstream)
                self.assertEqual(cls.auth_resource, "contents")
                fn = getattr(cls, method)
                self.assertEqual(fn._auth_spec, ("read", "contents"))
        self.assertEqual(len(auth_calls), len(mod.ROUTES))

        src = (ROOT / "components/jupyterlab-tabular-viewer/scidesktop_tabular_viewer.py").read_text()
        self.assertNotIn("{e}", src)


class StopSupervisorTests(unittest.TestCase):
    def test_stop_supervisors_signals_multiple_processes_in_parallel(self):
        sys.path.insert(0, str(STARTUP_OPT))
        try:
            import stop_supervisor
        finally:
            if str(STARTUP_OPT) in sys.path:
                sys.path.remove(str(STARTUP_OPT))

        marker = "scidesktop_parallel_stop_test_marker"
        script = (
            "import signal, time; "
            "signal.signal(signal.SIGTERM, lambda *_: (time.sleep(0.4), exit(0))); "
            "time.sleep(30)"
        )
        p1 = subprocess.Popen([sys.executable, "-c", script, marker])
        p2 = subprocess.Popen([sys.executable, "-c", script, marker])
        try:
            time.sleep(0.1)
            t0 = time.monotonic()
            stop_supervisor.stop_supervisors([(p1.pid, marker, 5), (p2.pid, marker, 5)])
            elapsed = time.monotonic() - t0
            p1.wait(timeout=2)
            p2.wait(timeout=2)
            # Sequential would take >= 0.8s; parallel should complete in ~0.4-0.6s.
            self.assertLess(elapsed, 1.5)
        finally:
            for proc in (p1, p2):
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()

    def test_stop_supervisors_falls_back_to_kill_when_pidfd_unavailable(self):
        sys.path.insert(0, str(STARTUP_OPT))
        try:
            import stop_supervisor
        finally:
            if str(STARTUP_OPT) in sys.path:
                sys.path.remove(str(STARTUP_OPT))

        marker = "scidesktop_pidfd_fallback_marker"
        script = "import signal, time; signal.signal(signal.SIGTERM, lambda *_: exit(0)); time.sleep(30)"
        proc = subprocess.Popen([sys.executable, "-c", script, marker])
        try:
            time.sleep(0.1)
            with patch.object(
                stop_supervisor.os,
                "pidfd_open",
                side_effect=OSError(errno.ENOSYS, "Function not implemented"),
            ):
                stop_supervisor.stop_supervisors([(proc.pid, marker, 5)])
            self.assertEqual(proc.wait(timeout=2), 0)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()


class ResourceLimitsTests(unittest.TestCase):
    SCRIPT = ROOT / "components/startup/rootfs/opt/scidesktop/resource-limits"

    def _run(self, env_extra):
        env = {k: v for k, v in os.environ.items() if k not in ("CPU_LIMIT", "MEM_LIMIT")}
        env.update(env_extra)
        res = subprocess.run([str(self.SCRIPT)], capture_output=True, text=True, env=env, check=True)
        out = {}
        for line in res.stdout.splitlines():
            if "=" in line:
                k, v = line.split("=", 1)
                out[k] = v
        return out

    def test_v2_nested_cgroup_and_cpuset(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "cg"
            sub = root / "kubepods" / "pod1"
            sub.mkdir(parents=True)
            (root / "cgroup.controllers").write_text("cpu memory cpuset\n")
            (root / "cpu.max").write_text("max 100000\n")
            (root / "memory.max").write_text("max\n")
            (sub / "cpu.max").write_text("200000 100000\n")
            (sub / "memory.max").write_text("1073741824\n")
            (sub / "cpuset.cpus.effective").write_text("0\n")
            proc_cg = Path(tmp) / "proc_cgroup"
            proc_cg.write_text("0::/kubepods/pod1\n")

            vals = self._run({
                "SCIDESKTOP_CGROUP_ROOT": str(root),
                "SCIDESKTOP_PROC_CGROUP": str(proc_cg),
            })
            self.assertEqual(vals["MEM_LIMIT"], "1073741824")
            self.assertEqual(vals["CPU_LIMIT"], "1")

    def test_v1_hierarchical_memory_limit(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "cg"
            mem = root / "memory" / "job1"
            mem.mkdir(parents=True)
            (mem / "memory.limit_in_bytes").write_text("9223372036854771712\n")
            (mem / "memory.stat").write_text("cache 100\nhierarchical_memory_limit 536870912\n")
            proc_cg = Path(tmp) / "proc_cgroup"
            proc_cg.write_text("4:memory:/job1\n")

            vals = self._run({
                "SCIDESKTOP_CGROUP_ROOT": str(root),
                "SCIDESKTOP_PROC_CGROUP": str(proc_cg),
            })
            self.assertEqual(vals["MEM_LIMIT"], "536870912")


class SelkiesAndCvmfsHardeningTests(unittest.TestCase):
    def test_selkies_config_pops_operator_password_from_environ(self):
        sys.path.insert(0, str(STARTUP_OPT))
        prev = os.environ.get("SELKIES_BASIC_AUTH_PASSWORD")
        os.environ["SELKIES_BASIC_AUTH_PASSWORD"] = "op-secret-pw"
        try:
            c = types.SimpleNamespace(
                ServerProxy=types.SimpleNamespace(servers={}),
                ServerApp=types.SimpleNamespace(jpserver_extensions={}),
            )
            cfg = ROOT / "components/selkies/rootfs/etc/scidesktop/jupyter_server_config.d/selkies.py"
            exec(compile(cfg.read_text(encoding="utf-8"), str(cfg), "exec"), {"c": c})
            self.assertNotIn("SELKIES_BASIC_AUTH_PASSWORD", os.environ)
            self.assertEqual(
                c.ServerProxy.servers["desktop"]["environment"]["SELKIES_BASIC_AUTH_PASSWORD"],
                "op-secret-pw",
            )
        finally:
            if str(STARTUP_OPT) in sys.path:
                sys.path.remove(str(STARTUP_OPT))
            if prev is None:
                os.environ.pop("SELKIES_BASIC_AUTH_PASSWORD", None)
            else:
                os.environ["SELKIES_BASIC_AUTH_PASSWORD"] = prev

    def test_cvmfs_render_config_rejects_unsafe_cache_base_and_sets_nosuid(self):
        script = ROOT / "components/os-ubuntu/rootfs/usr/local/bin/before-notebook.d/20-cvmfs"
        env = dict(os.environ)
        env["CVMFS_CACHE_BASE"] = "/tmp/untrusted"
        env["SCIDESKTOP_CVMFS_REPOSITORIES"] = "neurodesk.ardc.edu.au,../bad repo"
        res = subprocess.run(
            [str(script), "--render-config", "-"],
            capture_output=True,
            text=True,
            env=env,
            check=True,
        )
        self.assertIn("CVMFS_CACHE_BASE='/var/lib/cvmfs'", res.stdout)
        self.assertIn("CVMFS_SUID='no'", res.stdout)
        self.assertIn("CVMFS_REPOSITORIES='neurodesk.ardc.edu.au'", res.stdout)


class AstraAndBakeHardeningTests(unittest.TestCase):
    def test_astra_annex_standin_rejects_traversal(self):
        adapter_path = ROOT / "components/astra-viewer/neurodesk_astra_view/adapter.py"
        tree = ast.parse(adapter_path.read_text(encoding="utf-8"))
        ns = {"re": __import__("re")}
        for node in tree.body:
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name) and target.id == "_ANNEX_REL_TARGET_RE":
                        exec(compile(ast.Module([node], []), str(adapter_path), "exec"), ns)
            elif isinstance(node, ast.FunctionDef) and node.name == "_is_safe_annex_standin":
                exec(compile(ast.Module([node], []), str(adapter_path), "exec"), ns)
        fn = ns["_is_safe_annex_standin"]
        self.assertTrue(fn("../../.git/annex/objects/ab/cd/SHA256E-s10--deadbeef/SHA256E-s10--deadbeef"))
        self.assertTrue(fn(".git/annex/objects/ab/cd/WORM-s1--foo%20bar+1=2&3/WORM-s1--foo%20bar+1=2&3"))
        self.assertFalse(fn("/tmp/.git/annex/objects/../../../../etc/passwd"))
        self.assertFalse(fn(".git/annex/objects/../../etc/passwd"))

    def test_cvmfs_domain_modules_cleans_mkdir_lock_fallback(self):
        import hashlib
        import json

        script = ROOT / "components/sciget-all/rootfs/opt/scidesktop/cvmfs-domain-modules"
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            fake_bin = tmp_path / "bin"
            fake_bin.mkdir()
            # Stub flock to simulate ENOSYS / unsupported filesystem lock.
            flock_stub = fake_bin / "flock"
            flock_stub.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
            flock_stub.chmod(0o755)
            home = tmp_path / "home"
            home.mkdir()
            cvmfs_root = tmp_path / "cvmfs"
            (cvmfs_root / "containers/modules").mkdir(parents=True)
            cat_file = tmp_path / "catalogs.json"
            cat_url = "https://example.invalid/apps.json"
            cat_file.write_text(
                json.dumps([{"name": "demo", "url": cat_url, "domain": "demo", "dir": str(cvmfs_root)}]),
                encoding="utf-8",
            )
            cat_hash = hashlib.sha256(f"{cat_url}\ndemo".encode()).hexdigest()[:12]
            apps_dir = home / ".cache/sciget/catalogs" / f"demo-{cat_hash}"
            apps_dir.mkdir(parents=True)
            (apps_dir / "apps.json").write_text("{}\n", encoding="utf-8")

            env = dict(os.environ)
            env["PATH"] = f"{fake_bin}:{env.get('PATH', '/usr/bin:/bin')}"
            env["HOME"] = str(home)
            env["XDG_CACHE_HOME"] = str(home / ".cache")
            env["XDG_CONFIG_HOME"] = str(home / ".config")
            env["SCIGET_SYSTEM_CATALOGS"] = str(cat_file)
            env["SCIGET_SYSTEM_CONFIG"] = str(tmp_path / "no-sys-config.json")
            env["SCIGET_CONFIG"] = str(tmp_path / "no-user-config.json")
            env["NEURODESK_CVMFS_ROOT"] = str(cvmfs_root)
            env["SCIDESKTOP_CVMFS_MODE"] = "external"
            env["SCIDESKTOP_LMOD_CACHE_WARMUP"] = "no"

            view_base = home / ".cache/sciget/cvmfs-modules"
            for _ in range(2):
                t0 = time.monotonic()
                subprocess.run([str(script), "--sync"], env=env, check=True, capture_output=True)
                self.assertLess(time.monotonic() - t0, 5.0)
                stamps = list(view_base.rglob(f"demo-{cat_hash}.stamp"))
                self.assertEqual(len(stamps), 1)
                lock_dirs = list(view_base.rglob("*.lock.d"))
                self.assertEqual(lock_dirs, [])
                snapshots = list(view_base.rglob(".apps-snapshot.*"))
                self.assertEqual(snapshots, [])

    def test_bake_args_write_only_modes_omit_cache_from_and_keep_cache_to(self):
        script = ROOT / ".github/scripts/bake-args"
        env = dict(os.environ, CACHE_REPO="ghcr.io/scigetorg/scidesktop-cache")
        for mode, expected_to in (
            ("write-cache", ".cache-to="),
            ("write-only", ".cache-to="),
            ("write-test-only", "-test.cache-to="),
            ("write-image-only", ".cache-to="),
        ):
            res = subprocess.run([str(script), "amd64", "ci", mode], capture_output=True, text=True, env=env, check=True)
            lines = res.stdout.splitlines()
            self.assertTrue(any(expected_to in line for line in lines), mode)
            if mode.endswith("-only"):
                self.assertFalse(any(".cache-from=" in line for line in lines), mode)


if __name__ == "__main__":
    unittest.main()
