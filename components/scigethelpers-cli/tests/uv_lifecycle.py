"""The scigethelpers uv kernel lifecycle, run with Jupyter's Python as the
notebook user (test_scigethelpers_cli.py): init in a folder with a space in
its name, a cell on the registered kernel through jupyter_client, a move
and an offline rebuild, a cell again, a rollback when the kernelspec cannot
be written, and remove. Prints UV_LIFECYCLE_OK. Everything is in a
temporary folder it removes."""
import json
import os
import subprocess
import tempfile
from pathlib import Path
from jupyter_client import KernelManager
from jupyter_client.kernelspec import KernelSpecManager

with tempfile.TemporaryDirectory() as td:
    tmp = Path(td)
    project = tmp / "analysis uv"
    project.mkdir()
    data_dir = tmp / "jupyter"
    env = dict(
        os.environ,
        JUPYTER_DATA_DIR=str(data_dir),
        UV_CACHE_DIR=str(tmp / "uv-cache"),
        UV_PYTHON="/opt/conda/bin/python",
        UV_PYTHON_DOWNLOADS="never",
    )
    env.pop("UV_OFFLINE", None)

    def run_uv(action, folder, extra_env=None):
        e = dict(env, **(extra_env or {}))
        r = subprocess.run(["scigethelpers", "uv", action, str(folder)], env=e, capture_output=True, text=True, timeout=300)
        assert r.returncode == 0, f"scigethelpers uv {action} failed:\n{r.stdout}\n{r.stderr}"

    run_uv("init", project)
    specs = list((data_dir / "kernels").glob("*/kernel.json"))
    assert len(specs) == 1, specs
    spec_data = json.loads(specs[0].read_text())
    assert spec_data["argv"][0] == "/opt/scigethelpers-cli/lib/kernel_wrapper.sh", spec_data["argv"]
    kernel_name = specs[0].parent.name

    # Verify `scigethelpers uv list --json` sees the registered kernel.
    list_res = subprocess.run(["scigethelpers", "uv", "list", "--json"], env=env, capture_output=True, text=True, timeout=30)
    assert list_res.returncode == 0, list_res.stderr
    listed = json.loads(list_res.stdout)["kernels"]
    assert len(listed) == 1 and listed[0]["name"] == kernel_name and listed[0]["available"] is True, listed

    # Discover an expected MODULEPATH entry from the live modulepath.d provider
    # and prove kernel_wrapper.sh / launch() restores it even when MODULEPATH
    # is unset in the launching Jupyter server environment.
    mp_probe = subprocess.run(
        ["/etc/scidesktop/modulepath.d/50-sciget"],
        capture_output=True, text=True, timeout=15,
    )
    expected_mod_dirs = [line.strip() for line in mp_probe.stdout.splitlines() if line.strip()]
    assert expected_mod_dirs, f"50-sciget returned no module directories: {mp_probe.stderr}"
    late_mod_dir = Path(expected_mod_dirs[0])

    def exec_on_kernel(kname, folder, expect_mod_dir=None):
        km = KernelManager(
            kernel_name=kname,
            kernel_spec_manager=KernelSpecManager(kernel_dirs=[str(data_dir / "kernels")]),
        )
        start_env = dict(os.environ, CONDA_PREFIX="/other-env", PYTHONPATH="/missing")
        start_env.pop("MODULEPATH", None)
        start_env.pop("_SCIGETHELPERS_MODULEPATH_REFRESHED", None)
        km.start_kernel(cwd=str(folder), env=start_env)
        try:
            kc = km.blocking_client()
            kc.start_channels()
            try:
                kc.wait_for_ready(timeout=60)
                mod_check = (
                    f"assert {str(expect_mod_dir)!r} in os.environ.get('MODULEPATH', '').split(':'), os.environ.get('MODULEPATH')\n"
                    if expect_mod_dir else ""
                )
                code = (
                    "import os, sys\n"
                    f"assert sys.prefix == {str(folder / '.venv')!r}, sys.prefix\n"
                    "assert 'CONDA_PREFIX' not in os.environ\n"
                    "assert 'PYTHONPATH' not in os.environ\n"
                    + mod_check
                    + "print('UV_KERNEL_OK')\n"
                )
                msg_id = kc.execute(code)
                out = []
                while True:
                    msg = kc.get_iopub_msg(timeout=30)
                    if msg.get("parent_header", {}).get("msg_id") != msg_id:
                        continue
                    if msg["msg_type"] == "stream":
                        out.append(msg["content"]["text"])
                    elif msg["msg_type"] == "error":
                        raise AssertionError(msg["content"])
                    elif msg["msg_type"] == "status" and msg["content"]["execution_state"] == "idle":
                        break
                assert "UV_KERNEL_OK" in "".join(out), out
            finally:
                kc.stop_channels()
        finally:
            km.shutdown_kernel(now=True)

    exec_on_kernel(kernel_name, project, expect_mod_dir=late_mod_dir)

    # Also verify a legacy kernelspec (without kernel_wrapper.sh in argv) still
    # refreshes MODULEPATH inside launch().
    legacy_spec = dict(spec_data, argv=spec_data["argv"][1:])
    specs[0].write_text(json.dumps(legacy_spec, indent=2) + "\n")
    exec_on_kernel(kernel_name, project, expect_mod_dir=late_mod_dir)
    specs[0].write_text(json.dumps(spec_data, indent=2) + "\n")

    # Move the project, rebuild offline, re-execute, and cleanly remove.
    moved = tmp / "renamed analysis"
    project.rename(moved)
    run_uv("rebuild", moved, {"UV_OFFLINE": "1"})
    specs2 = list((data_dir / "kernels").glob("*/kernel.json"))
    moved_spec = [s for s in specs2 if json.loads(s.read_text())["metadata"]["scigethelpers_uv"]["project"] == str(moved)]
    assert len(moved_spec) == 1, specs2
    exec_on_kernel(moved_spec[0].parent.name, moved)

    # Verify atomic rollback if kernelspec publication fails after venv rebuild.
    sentinel = moved / ".venv" / "rollback_sentinel.txt"
    sentinel.write_text("keep-me")
    spec_dir = moved_spec[0].parent
    before_spec = moved_spec[0].read_bytes()
    os.chmod(spec_dir, 0o500)
    try:
        r_fail = subprocess.run(
            ["scigethelpers", "uv", "rebuild", str(moved)],
            env=dict(env, UV_OFFLINE="1"),
            capture_output=True,
            text=True,
            timeout=300,
        )
        assert r_fail.returncode != 0, f"expected kernelspec publication failure: {r_fail.stdout}"
        assert sentinel.read_text() == "keep-me", "rebuild did not roll back .venv on kernelspec failure"
        assert moved_spec[0].read_bytes() == before_spec, "rebuild corrupted existing kernel.json on publication failure"
        assert not list(moved.glob(".venv.scigethelpers_uv-backup-*"))
    finally:
        os.chmod(spec_dir, 0o700)

    run_uv("remove", moved)
    assert not moved_spec[0].parent.exists()
    print("UV_LIFECYCLE_OK")
