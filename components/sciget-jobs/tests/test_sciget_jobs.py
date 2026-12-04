"""sciget-jobs (components/sciget-jobs) in a running image:
verifies the installed `/usr/local/bin/sciget-jobs` CLI, `scigethelpers jobs`
dispatch, `verify_remote_jobs.py` under `python -O`, and a real DataLad
snapshot, collection, archive and offline restore round trip.
"""
import textwrap

from harness.session import NB_USER

SMOKE_SCRIPT = textwrap.dedent("""\
    import getpass
    import json
    import os
    from pathlib import Path
    import shutil
    import subprocess
    import sys
    import tempfile

    helper = Path("/usr/local/bin/sciget-jobs")
    assert helper.is_file()
    assert helper.stat().st_uid == 0
    assert helper.stat().st_mode & 0o022 == 0

    res = subprocess.run([str(helper), "--help"], capture_output=True, text=True, check=False)
    assert res.returncode == 0, res.stderr
    assert res.stdout.startswith("usage: sciget-jobs "), res.stdout
    assert "collect" in res.stdout and "archive" in res.stdout
    assert "neurodesk" not in res.stdout.lower(), res.stdout

    via_helpers = subprocess.run(["scigethelpers", "jobs", "--help"], capture_output=True, text=True, check=False)
    assert via_helpers.returncode == 0, via_helpers.stderr
    assert via_helpers.stdout == res.stdout

    verify_script = Path("/opt/sciget-jobs/verify_remote_jobs.py")
    assert verify_script.is_file()
    assert verify_script.stat().st_uid == 0
    assert verify_script.stat().st_mode & 0o022 == 0

    apptainer_help = subprocess.run(["apptainer", "exec", "--help"], capture_output=True, text=True, check=True)
    assert "--no-mount" in apptainer_help.stdout

    sys.path.insert(0, "/opt/sciget-jobs")
    from sciget_jobs import client, core, data

    with tempfile.TemporaryDirectory(prefix="sj-smoke-", dir="/tmp") as raw_tmp:
        tmp_path = Path(raw_tmp)
        binaries = tmp_path / "bin"
        binaries.mkdir()

        def executable(path, text):
            path.write_text(text)
            path.chmod(0o755)

        executable(binaries / "ssh", f\"\"\"#!{sys.executable}
import os, sys
args = sys.argv[1:]
while args and args[0] in ("-o", "-O"):
    if args[0] == "-O":
        sys.exit(0)
    args = args[2:]
os.execvp("sh", ["sh", "-c", args[1]])
\"\"\")
        executable(binaries / "sbatch", f\"\"\"#!{sys.executable}
import os, pathlib, subprocess, sys
if sys.argv[1:] == ["--version"]:
    print("slurm fixture"); sys.exit(0)
if "--test-only" in sys.argv:
    sys.exit(0)
options = dict(arg[2:].split("=", 1) for arg in sys.argv[1:] if "=" in arg)
code = subprocess.run(["sh", "-c", sys.stdin.read()],
                      env=dict(os.environ, SLURM_JOB_ID="77", SLURM_RESTART_COUNT="0")).returncode
pathlib.Path({str(tmp_path / 'sacct.rows')!r}).write_text("|".join([
    "77", options["job-name"], options["comment"], "COMPLETED" if code == 0 else "FAILED",
    f"{{code}}:0", {getpass.getuser()!r}]) + "\\n")
print("77")
\"\"\")
        executable(binaries / "sacct", f"#!/bin/sh\\ncat {tmp_path / 'sacct.rows'} 2>/dev/null || true\\n")
        executable(binaries / "squeue", "#!/bin/sh\\n")
        executable(binaries / "apptainer", f\"\"\"#!{sys.executable}
import subprocess, sys
args = sys.argv[1:]
if args == ["--version"]:
    print("apptainer version fixture"); sys.exit(0)
binds, index = {{}}, 1
while args[index].startswith("--"):
    if args[index] == "--bind":
        source, target, _ = args[index + 1].split(":")
        binds[target] = source
    elif args[index] == "--no-mount":
        assert args[index + 1] == "hostfs", args[index:index + 2]
    index += 2 if args[index] in ("--bind", "--pwd", "--no-mount") else 1
command = [binds["/inputs"] + a[7:] if a.startswith("/inputs") else
           binds["/outputs"] + a[8:] if a.startswith("/outputs") else a
           for a in args[index + 1:]]
sys.exit(subprocess.run(command, cwd=binds["/outputs"]).returncode)
\"\"\")

        os.environ["PATH"] = f"{binaries}:{os.environ['PATH']}"
        for role in ("AUTHOR", "COMMITTER"):
            os.environ[f"GIT_{role}_NAME"] = "Job test"
            os.environ[f"GIT_{role}_EMAIL"] = "job@test.invalid"

        with tempfile.TemporaryDirectory(prefix="sj-home-", dir="/tmp") as home:
            os.environ["HOME"] = home
            source = tmp_path / "source"
            data.create(source)
            core.run(["datalad", "create", "-d", source, source / "a"])
            (source / "a" / "numbers.bin").write_bytes(b"1\\n2\\n3\\n")
            data.save(source / "a", "Inputs")
            (source / "analyze.sh").write_text('cat "$1" > "$2"\\n')
            core.run(["datalad", "save", "-r", "-d", source, "-m", "Pinned input"])
            image = tmp_path / "image.sif"
            image.write_bytes(b"software artifact used only in this storage test")
            request = {
                "inputs": ["analyze.sh", "a/numbers.bin"],
                "command": ["sh", "/inputs/analyze.sh", "/inputs/a/numbers.bin", "/outputs/result.txt"],
                "validate": ["test", "-s", "/outputs/result.txt"],
                "outputs": ["result.txt"],
            }
            site = {
                "host": "fixture",
                "python": sys.executable,
                "path": os.environ["PATH"],
                "state_root": str(tmp_path / "journal"),
                "data_root": str(tmp_path / "scratch"),
            }
            state = tmp_path / "client"
            cli = client.Client(site, state)
            run_id = cli.prepare(source, image, request)["run_id"]
            assert cli.submit(run_id)["state"] == "accepted"
            collection = cli.collect(run_id)
            assert (Path(collection["path"]) / "result.txt").read_bytes() == b"1\\n2\\n3\\n"
            archive = cli.archive(run_id, tmp_path / "archives")
            for path in (tmp_path / "scratch").rglob("*"):
                if not path.is_symlink():
                    path.chmod(0o700 if path.is_dir() else 0o600)
            shutil.rmtree(tmp_path / "scratch")
            os.environ["GIT_SSH_COMMAND"] = "/bin/false"
            os.environ["GIT_ALLOW_PROTOCOL"] = "file"
            restored = client.restore(archive["path"], tmp_path / "restored")
            assert restored["run_id"] == run_id
            assert (tmp_path / "restored/output/result.txt").read_bytes() == b"1\\n2\\n3\\n"
            assert (tmp_path / "restored/input/data/a/numbers.bin").read_bytes() == b"1\\n2\\n3\\n"
    print("SCIGET_JOBS_OK")
""")


def test_sciget_jobs_cli_and_round_trip(session):
    result = session.exec("/opt/conda/bin/python3", "-", user=NB_USER, input=SMOKE_SCRIPT)
    out = result.stdout + result.stderr
    assert result.returncode == 0, out
    assert "SCIGET_JOBS_OK" in result.stdout.splitlines(), out
