#!/usr/bin/env python3
"""Unit tests for security and resilience hardening across stack helpers."""

import ast
import errno
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import types
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parent.parent
STARTUP_OPT = ROOT / "components/startup/rootfs/opt/scidesktop"


class TabularViewerAuthTests(unittest.IsolatedAsyncioTestCase):
    async def test_registered_routes_require_contents_read_and_hide_reader_errors(self):
        def fake_authorized(*, action, resource):
            def decorator(fn):
                async def guarded(handler):
                    handler.authorize(action, resource)
                    await fn(handler)
                return guarded
            return decorator

        class FakeAPIHandler:
            def __init__(self):
                self.log = Mock()
                self.authorize = Mock()
                self.set_status = Mock()
                self.finish = Mock()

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
        server = Mock()
        server.web_app.settings = {"base_url": "/user/alice"}
        mod._load_jupyter_server_extension(server)
        _, routes = server.web_app.add_handlers.call_args.args
        handlers = dict(routes)
        prefix = "/user/alice/jupyterlab-tabular-data-viewer-extension/"
        methods = {"metadata": "post", "data": "post", "column-stats": "post", "unique-values": "post", "download": "get"}
        self.assertCountEqual([path for path, _ in routes], [prefix + name for name in methods])
        with patch.object(mod, "upstream_routes", side_effect=ImportError("private reader path")) as load:
            for route, method in methods.items():
                with self.subTest(route=route):
                    handler = handlers[prefix + route]()
                    self.assertEqual(handler.auth_resource, "contents")
                    respond = getattr(handler, method)

                    handler.authorize.side_effect = PermissionError
                    with self.assertRaises(PermissionError):
                        await respond()
                    handler.authorize.assert_called_once_with("read", "contents")
                    load.assert_not_called()

                    handler.authorize.side_effect = None
                    await respond()
                    load.assert_called_once()
                    load.reset_mock()
                    handler.set_status.assert_called_once_with(503)
                    handler.finish.assert_called_once()
                    body = json.loads(handler.finish.call_args.args[0])
                    self.assertIn("not available", body["error"])
                    self.assertNotIn("private reader path", str(body))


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

    def test_bake_cache_writes_are_partitioned_by_build_and_can_skip_reads(self):
        script = ROOT / ".github/scripts/bake-args"
        env = dict(os.environ, CACHE_REPO="ghcr.io/scigetorg/scidesktop-cache", SCIDESKTOP_VERSION="2026-12-01")
        components = {p.parent.name for p in ROOT.glob("components/*/Dockerfile")}
        images = {p.parent.name for p in ROOT.glob("images/*/Dockerfile")}
        for mode, targets in (
            ("write-cache", components | {"scidesktop"}),
            ("write-only", components | {"scidesktop"}),
            ("write-test-only", {f"{name}-test" for name in components}),
            ("write-image-only", images - {"scidesktop"}),
        ):
            with self.subTest(mode=mode):
                res = subprocess.run([str(script), "amd64", "ci", mode], capture_output=True, text=True, env=env, check=True)
                lines = res.stdout.splitlines()
                writes = [line.split(".", 1)[0].removeprefix("--set=") for line in lines if ".cache-to=" in line]
                self.assertCountEqual(writes, targets)
                reads = [line for line in lines if ".cache-from=" in line]
                self.assertEqual(bool(reads), mode == "write-cache")


class SecurityProfileHardeningTests(unittest.TestCase):
    def test_seccomp_profile_is_pure_oci_and_blocks_high_risk_interfaces(self):
        doc = json.loads((ROOT / "deploy/seccomp-apptainer.json").read_text(encoding="utf-8"))
        self.assertEqual(doc["defaultAction"], "SCMP_ACT_ERRNO")
        self.assertEqual(doc["defaultErrnoRet"], 1)

        arch_map = {e["architecture"]: set(e.get("subArchitectures") or []) for e in doc["archMap"]}
        self.assertEqual(arch_map, {
            "SCMP_ARCH_X86_64": {"SCMP_ARCH_X86"},
            "SCMP_ARCH_AARCH64": {"SCMP_ARCH_ARM"},
        })

        allow_rules = [r for r in doc["syscalls"] if r.get("action") == "SCMP_ACT_ALLOW"]
        for rule in doc["syscalls"]:
            self.assertNotIn("includes", rule, "pure OCI seccomp JSON must not rely on Moby-only includes")
            self.assertNotIn("excludes", rule, "pure OCI seccomp JSON must not rely on Moby-only excludes")

        allowed_names = {n for r in allow_rules for n in r["names"]}
        for req in (
            "unshare", "clone", "clone3", "setns", "mount", "umount2",
            "pivot_root", "chroot", "sethostname", "pidfd_open",
            "pidfd_send_signal", "memfd_create",
        ):
            self.assertIn(req, allowed_names)

        for blocked in (
            "io_uring_setup", "io_uring_enter", "io_uring_register",
            "bpf", "userfaultfd", "kexec_load", "kexec_file_load",
            "open_by_handle_at", "name_to_handle_at", "perf_event_open",
            "ptrace", "keyctl", "add_key", "request_key",
            "init_module", "finit_module", "delete_module",
            "reboot", "swapon", "swapoff",
            "modify_ldt", "adjtimex", "clock_adjtime", "clock_adjtime64",
            "fanotify_init", "fanotify_mark", "remap_file_pages",
            "memfd_secret", "pidfd_getfd", "setdomainname", "socketcall",
        ):
            self.assertNotIn(blocked, allowed_names)

        socket_rules = [r for r in allow_rules if "socket" in r["names"]]
        self.assertTrue(socket_rules)
        for rule in socket_rules:
            self.assertEqual(rule["names"], ["socket"])
            args = {a["index"]: a for a in rule.get("args") or []}
            self.assertIn(0, args)
            fam = args[0]["value"]
            if fam in (2, 10):
                self.assertEqual(args[1]["op"], "SCMP_CMP_MASKED_EQ")
                self.assertEqual(args[1]["value"], 15)
                self.assertIn(args[1]["valueTwo"], (1, 2))
            elif fam == 16:
                self.assertEqual(args[2]["op"], "SCMP_CMP_EQ")
                self.assertIn(args[2]["value"], (0, 4, 15))
            else:
                self.assertEqual(fam, 1)

        socketpair_rules = [r for r in allow_rules if "socketpair" in r["names"]]
        self.assertEqual(len(socketpair_rules), 1)
        self.assertEqual(socketpair_rules[0]["args"], [{"index": 0, "value": 1, "op": "SCMP_CMP_EQ"}])

        ioctl_rules = [r for r in allow_rules if "ioctl" in r["names"]]
        self.assertEqual(len(ioctl_rules), 32)
        expected_ioctl = [
            [{"index": 1, "value": 1 << bit, "valueTwo": (~0x5412) & (1 << bit), "op": "SCMP_CMP_MASKED_EQ"}]
            for bit in range(32)
        ]
        self.assertEqual([r["args"] for r in ioctl_rules], expected_ioctl)

        socketcall_denies = [
            r for r in doc["syscalls"]
            if "socketcall" in (r.get("names") or [])
            and r.get("action") == "SCMP_ACT_ERRNO"
            and r.get("errnoRet") == 38
        ]
        self.assertEqual(len(socketcall_denies), 1)

    def test_apparmor_profile_narrowed_and_parses_cleanly(self):
        import shutil

        path = ROOT / "deploy/apparmor-scidesktop"
        lines = [
            line.split("#", 1)[0].strip()
            for line in path.read_text(encoding="utf-8").splitlines()
            if line.split("#", 1)[0].strip()
        ]
        self.assertIn("abi <abi/4.0>,", lines)
        for forbidden in ("network,", "capability,", "mount,"):
            self.assertNotIn(forbidden, lines)
        for dangerous_cap in (
            "sys_module", "sys_rawio", "sys_boot", "sys_time", "sys_pacct",
            "sys_tty_config", "mknod", "net_raw", "mac_admin", "mac_override",
            "syslog", "audit_write", "audit_control", "audit_read", "bpf",
            "perfmon", "checkpoint_restore", "wake_alarm", "block_suspend",
        ):
            self.assertNotIn(f"capability {dangerous_cap},", lines)
        for required in (
            "network inet stream,",
            "network inet dgram,",
            "network inet6 stream,",
            "network inet6 dgram,",
            "network unix,",
            "network netlink,",
            "unix,",
            "userns,",
            "pivot_root,",
            "mount fstype=tmpfs,",
            "mount fstype=overlay,",
            "mount fstype={fuse,fuse.*},",
            "signal (receive) peer=runc,",
            "signal (receive) peer=crun,",
            "deny @{PROC}/sys/** w,",
            "deny /sys/** wklx,",
            "deny /dev/{mem,kmem,port,kmsg} rwklx,",
        ):
            self.assertIn(required, lines)

        parser = shutil.which("apparmor_parser", path=f"/usr/sbin:/sbin:{os.environ.get('PATH', '')}")
        if parser:
            res = subprocess.run([parser, "-Q", "-T", str(path)], capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)

    def test_blocked_syscall_table_matches_headers_and_seccomp_profile(self):
        import json
        import re

        seccomp = json.loads((ROOT / "deploy/seccomp-apptainer.json").read_text(encoding="utf-8"))
        allowed = {
            n
            for r in seccomp["syscalls"]
            if r.get("action") == "SCMP_ACT_ALLOW"
            for n in r["names"]
        }
        mod_path = ROOT / "test/core/test_security_profiles.py"
        tree = ast.parse(mod_path.read_text(encoding="utf-8"))
        ns = {}
        for node in tree.body:
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name) and target.id == "BLOCKED_SYSCALLS":
                        ns["BLOCKED_SYSCALLS"] = ast.literal_eval(node.value)
        blocked_by_arch = ns["BLOCKED_SYSCALLS"]
        self.assertEqual(set(blocked_by_arch), {"x86_64", "aarch64"})
        for arch, mapping in blocked_by_arch.items():
            for name in mapping:
                self.assertNotIn(name, allowed, f"{arch}: {name} is in BLOCKED_SYSCALLS but allowed in seccomp")

        header_checks = [
            ("x86_64", Path("/usr/include/x86_64-linux-gnu/asm/unistd_64.h"), r"#define __NR_(\w+)\s+(\d+)"),
            ("aarch64", Path("/usr/include/asm-generic/unistd.h"), r"#define __NR(?:3264)?_(\w+)\s+(\d+)"),
        ]
        for arch, hdr_path, pattern in header_checks:
            if not hdr_path.is_file():
                continue
            hdr_map = {m.group(1): int(m.group(2)) for m in re.finditer(pattern, hdr_path.read_text())}
            for name, nr in blocked_by_arch[arch].items():
                self.assertEqual(nr, hdr_map.get(name), f"{arch} __NR_{name} mismatch")


if __name__ == "__main__":
    unittest.main()
