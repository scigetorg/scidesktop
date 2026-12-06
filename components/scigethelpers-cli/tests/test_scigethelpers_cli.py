"""The scigethelpers command (components/scigethelpers-cli) as a terminal runs
it: a login shell of the notebook user in a session of its own, at 2 CPUs and
2 GB, with the session's Slurm queue up.

NOT TESTED: SCIGETHELPERS KERNEL ADD WITH A REAL TOOL CONTAINER. THAT NEEDS A
CONTAINER WITH ipykernel. The command's refusal of a module that is not a
container's is checked by the component's test.
"""
import json
import re
import subprocess
from pathlib import Path

import pytest
from harness.session import NB_USER, Session

UV_LIFECYCLE = Path(__file__).resolve().parent / "uv_lifecycle.py"


@pytest.fixture(scope="module")
def terminal(ref):
    s = Session(ref, cpus=2, memory="2g")
    try:
        s.run(timeout=120)
        try:
            s.sh("/opt/slurm/bin/slurm-session wait", timeout=180)
        except subprocess.TimeoutExpired:
            pass    # the queue's check says so
        yield s
    finally:
        s.remove()


def terminal_run(s, script):
    """The script in a login shell: its exit status and what a terminal shows,
    stdout and stderr together (the login shell's own stderr after it),
    stripped."""
    run = s.sh(f"{{\n{script}\n}} 2>&1")
    return run.returncode, (run.stdout + run.stderr).strip()


def run(s, script):
    return terminal_run(s, script)[1]


@pytest.mark.ports("scigethelpers-cli-smoke.sh", "scigethelpers --help lists the commands")
def test_help_lists_the_commands(terminal):
    out = run(terminal, "scigethelpers --help")
    for line in ("usage: scigethelpers <command>", "  cite ", "  kernel ", "  uv ", "  jobs ", "  agent preflight "):
        assert re.search(f"^{re.escape(line)}", out, re.M), f"--help has no line starting {line!r}:\n{out}"


@pytest.mark.parametrize("command, expected", [
    pytest.param("scigethelpers check slurm", "[PASS] slurm  partitions: scidesktop*", id="slurm",
                 marks=pytest.mark.ports("scigethelpers-cli-smoke.sh",
                                         "scigethelpers check slurm finds the session's queue")),
    pytest.param("scigethelpers check gpu", "[SKIP] gpu    no NVIDIA GPU visible in this container", id="gpu",
                 marks=pytest.mark.ports("scigethelpers-cli-smoke.sh", "scigethelpers check gpu skips without a GPU")),
    pytest.param("scigethelpers kernel list",
                 "No container kernels registered. Add one with: scigethelpers kernel add <module>", id="kernel-list",
                 marks=pytest.mark.ports("scigethelpers-cli-smoke.sh", "scigethelpers kernel list answers")),
    pytest.param("scigethelpers uv list", "No uv kernels registered. Create one with: scigethelpers uv init <dir>",
                 id="uv-list", marks=pytest.mark.ports("scigethelpers-cli-smoke.sh", "scigethelpers uv list answers")),
])
def test_command_answers(terminal, command, expected):
    assert run(terminal, command) == expected


@pytest.mark.ports("scigethelpers-cli-smoke.sh", "scigethelpers check t3 skips before T3 Code is started")
def test_check_t3_skips_before_t3_starts(terminal):
    code, out = terminal_run(terminal, "scigethelpers check t3")
    assert code == 0 and any(line.startswith("[SKIP] t3 ") for line in out.splitlines()), f"exit {code}:\n{out}"


@pytest.mark.ports("scigethelpers-cli-smoke.sh",
                   "scigethelpers info shows the components and the container's 2 CPUs and 2 GiB")
def test_info_shows_components_and_limits(terminal):
    info = run(terminal, "scigethelpers info")
    for line in (r"^Image: .*scigethelpers-cli.*slurm", r"^CPUs: +2$", r"^Memory: +2\.0 GiB$"):
        assert re.search(line, info, re.M), f"no line matching {line!r}:\n{info}"


@pytest.mark.ports("scigethelpers-cli-smoke.sh", "scigethelpers agent preflight --json reports Lmod and Slurm capacity")
def test_agent_preflight_reports_lmod_and_slurm(terminal):
    out = run(terminal, "scigethelpers agent preflight --json")
    report = json.loads(out)
    assert report["lmod"]["available"] and report["slurm_capacity"]["available"], out


CITE = r"""
modules="${HOME}/.local/share/sciget/modules/smokecat/smoketool"
mkdir -p "${modules}" && echo "whatis(\"smoke\")" > "${modules}/1.2.lua"
echo "package=${LMOD_PACKAGE_PATH:-}"
module use "${HOME}/.local/share/sciget/modules/smokecat" && module load smoketool/1.2
cut -f 1,2 "${HOME}/.local/state/scigethelpers/module-usage.tsv" | tr "\t" "/"
echo "{\"smoketool\": {\"apps\": {\"smoketool 1.2\": {\"version\": \"20260101\", \"exec\": \"\", \"image\": \"smoketool_1.2\"}}, \"categories\": [\"programming\"], \"citation\": \"Smoke, A. (2026). https://doi.org/10.0000/smoke\"}}" > /tmp/apps.json
SCIGETHELPERS_CITE_CATALOGUE_URL=file:///tmp/apps.json scigethelpers cite >/dev/null && grep -c "doi.org/10.0000/smoke" "${HOME}/CITATIONS.md"
"""


@pytest.mark.ports("scigethelpers-cli-smoke.sh", "a loaded module is recorded and scigethelpers cite writes its citation")
def test_loaded_module_is_cited(new_session):
    """In a session of its own, since it writes a module, the usage record
    and CITATIONS.md in the home. The catalogue is a local file: no network."""
    out = run(new_session(), CITE)
    assert out.splitlines() == ["package=/opt/scigethelpers-cli/lmod", "smoketool/1.2", "1"], out


@pytest.mark.ports("scigethelpers-cli-smoke.sh",
                   "scigethelpers uv init, kernel execution, move+offline rebuild, and remove passed")
def test_uv_kernel_lifecycle(terminal):
    """uv_lifecycle.py, with Jupyter's Python, in a temporary folder it removes."""
    result = terminal.exec("/opt/conda/bin/python", "-", user=NB_USER, input=UV_LIFECYCLE.read_text())
    out = result.stdout + result.stderr
    assert "UV_LIFECYCLE_OK" in result.stdout.splitlines(), "\n".join(out.splitlines()[-15:])
