#!/bin/bash
# Component test for sciget-jobs: verifies CLI help, runs the full unit suite
# and python -O verify_remote_jobs.py acceptance checks, runs a real DataLad
# snapshot -> collect -> archive -> offline restore round trip, and checks
# file permissions.
set -euo pipefail
export PATH="/opt/datalad/bin:/opt/conda/bin:${PATH}"
python=/opt/conda/bin/python

work="$(mktemp -d)"
trap 'rm -rf "${work}" || true' EXIT
export HOME="${work}/home"
mkdir -p "${HOME}"

# 1. CLI help works without a site or connection and reports sciget-jobs cleanly,
#    and the shipped Apptainer binary supports `--no-mount`.
apptainer_help="$(apptainer exec --help)"
grep -q -- '--no-mount' <<<"${apptainer_help}"
help_out="$(sciget-jobs --help)"
grep -q '^usage: sciget-jobs ' <<<"${help_out}"
grep -q 'connect HOST' <<<"${help_out}"
if grep -qi 'neurodesk' <<<"${help_out}"; then
    echo "unexpected neurodesk reference in sciget-jobs --help" >&2
    printf '%s\n' "${help_out}" >&2
    exit 1
fi

# 2. Full unit suite + python -O verify_remote_jobs.py checks.
"${python}" -m pytest -q -p no:cacheprovider --basetemp="${work}/pytest" \
    /tmp/checks/remote_jobs_suite.py \
    /tmp/checks/verify_remote_jobs_suite.py

# 3. End-to-end real DataLad snapshot, collect, archive and offline restore round trip.
"${python}" - "${work}/e2e" <<'PY'
import getpass
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile

sys.path.insert(0, "/opt/sciget-jobs")
from sciget_jobs import client, core, data

tmp_path = Path(sys.argv[1])
tmp_path.mkdir(parents=True)
binaries = tmp_path / "bin"
binaries.mkdir()

def executable(path, text):
    path.write_text(text)
    path.chmod(0o755)

executable(binaries / "ssh", f"""#!{sys.executable}
import os, sys
args = sys.argv[1:]
while args and args[0] in ("-o", "-O"):
    if args[0] == "-O":
        sys.exit(0)
    args = args[2:]
os.execvp("sh", ["sh", "-c", args[1]])
""")
executable(binaries / "sbatch", f"""#!{sys.executable}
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
""")
executable(binaries / "sacct", f"#!/bin/sh\ncat {tmp_path / 'sacct.rows'} 2>/dev/null || true\n")
executable(binaries / "squeue", "#!/bin/sh\n")
executable(binaries / "apptainer", f"""#!{sys.executable}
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
""")

os.environ["PATH"] = f"{binaries}:{os.environ['PATH']}"
for role in ("AUTHOR", "COMMITTER"):
    os.environ[f"GIT_{role}_NAME"] = "Job test"
    os.environ[f"GIT_{role}_EMAIL"] = "job@test.invalid"

with tempfile.TemporaryDirectory(prefix="sj-home-", dir="/tmp") as home:
    os.environ["HOME"] = home
    source = tmp_path / "source"
    data.create(source)
    core.run(["datalad", "create", "-d", source, source / "a"])
    (source / "a" / "numbers.bin").write_bytes(b"1\n2\n3\n")
    data.save(source / "a", "Inputs")
    (source / "analyze.sh").write_text('cat "$1" > "$2"\n')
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
    (tmp_path / "global-ignore").write_text("*.bin\nresult.txt\n")
    (tmp_path / "gitconfig").write_text(f"[core]\n\texcludesFile = {tmp_path / 'global-ignore'}\n")
    os.environ["GIT_CONFIG_GLOBAL"] = str(tmp_path / "gitconfig")
    state = tmp_path / "client"
    cli = client.Client(site, state)
    run_id = cli.prepare(source, image, request)["run_id"]
    manifest = cli.record(run_id)["manifest"]
    assert len(manifest["sources"]) == 2
    assert cli.submit(run_id)["state"] == "accepted"
    collection = cli.collect(run_id)
    output = Path(collection["path"])
    assert (output / "result.txt").read_bytes() == b"1\n2\n3\n"
    assert core.git(output, "rev-parse", "HEAD") == collection["commit"]
    execution = json.loads((output / "execution.json").read_text())
    assert execution["manifest"] == manifest
    assert cli.collect(run_id) == collection
    os.chdir(tmp_path)
    archive = cli.archive(run_id, Path("archives"))
    assert Path(archive["path"]).is_absolute()
    assert Path(archive["path"]).name.startswith(f"sciget-jobs-{run_id}-")
    os.chdir(source)
    assert cli.archive(run_id) == archive
    for path in (tmp_path / "scratch").rglob("*"):
        if not path.is_symlink():
            path.chmod(0o700 if path.is_dir() else 0o600)
    shutil.rmtree(tmp_path / "scratch")
    os.environ["GIT_SSH_COMMAND"] = "/bin/false"
    os.environ["GIT_ALLOW_PROTOCOL"] = "file"
    restored = client.restore(archive["path"], tmp_path / "restored")
    assert restored["run_id"] == run_id
    assert (tmp_path / "restored/output/result.txt").read_bytes() == b"1\n2\n3\n"
    assert (tmp_path / "restored/input/data/a/numbers.bin").read_bytes() == b"1\n2\n3\n"
    assert core.git(tmp_path / "restored/output", "rev-parse", "HEAD") == collection["commit"]
    try:
        client.restore(archive["path"], tmp_path / "restored-too-big", max_bytes=1)
        raise AssertionError("expected restore size limit error")
    except core.JobError as exc:
        assert "SCIGET_JOBS_MAX_RESTORE_BYTES" in str(exc), str(exc)
PY

# 4. Permissions and manifest check.
test -r /opt/scidesktop/manifest.d/sciget-jobs.json
if find /opt/sciget-jobs /usr/local/bin/sciget-jobs \
        ! -type l \( -perm /022 -o ! -readable \) -print | grep .; then
    echo "bad permissions on the files above" >&2
    exit 1
fi
echo "sciget-jobs: CLI, unit suite, verify_remote_jobs (-O), and DataLad round trip passed"
