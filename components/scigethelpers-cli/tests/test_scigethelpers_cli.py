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


def run(s, script):
    """A successful command in a notebook user's login shell, with both output streams."""
    result = s.sh(f"{{\n{script}\n}} 2>&1")
    out = (result.stdout + result.stderr).strip()
    assert result.returncode == 0, f"{script} exited {result.returncode}:\n{out}"
    return out


def test_help_lists_the_commands(terminal):
    out = run(terminal, "scigethelpers --help")
    for line in ("usage: scigethelpers <command>", "  cite ", "  kernel ", "  uv ", "  jobs ", "  agent preflight "):
        assert re.search(f"^{re.escape(line)}", out, re.M), f"--help has no line starting {line!r}:\n{out}"


@pytest.mark.parametrize("command, expected", [
    pytest.param("scigethelpers check slurm", "[PASS] slurm  partitions: scidesktop*", id="slurm"),
    pytest.param("scigethelpers check gpu", "[SKIP] gpu    no NVIDIA GPU visible in this container", id="gpu"),
    pytest.param("scigethelpers kernel list",
                 "No container kernels registered. Add one with: scigethelpers kernel add <module>", id="kernel-list"),
    pytest.param("scigethelpers uv list", "No uv kernels registered. Create one with: scigethelpers uv init <dir>",
                 id="uv-list"),
])
def test_command_answers(terminal, command, expected):
    assert run(terminal, command) == expected


def test_check_t3_skips_before_t3_starts(terminal):
    out = run(terminal, "scigethelpers check t3")
    assert any(line.startswith("[SKIP] t3 ") for line in out.splitlines()), out


def test_info_shows_components_and_limits(terminal):
    info = run(terminal, "scigethelpers info")
    for line in (r"^Image: .*scigethelpers-cli.*slurm", r"^CPUs: +2$", r"^Memory: +2\.0 GiB$"):
        assert re.search(line, info, re.M), f"no line matching {line!r}:\n{info}"


def test_agent_preflight_reports_lmod_and_slurm(terminal):
    out = run(terminal, "scigethelpers agent preflight --json")
    report = json.loads(out)
    assert report["lmod"]["available"] and report["slurm_capacity"]["available"], out
    assert len(report["system_guidance"]) == 4, report["system_guidance"]
    assert any(c["name"] == "limits" for c in report["checks"]), report["checks"]


def test_check_limits_and_share_outputs(terminal):
    limits = run(terminal, "scigethelpers check limits")
    assert re.match(r"^\[(PASS|WARN)\] limits ", limits), limits

    check_share = run(terminal, "scigethelpers check --share gpu t3 limits")
    parsed_check = json.loads(check_share)
    assert parsed_check["schema"] == "scidesktop.share.check/v1"
    assert [c["name"] for c in parsed_check["checks"]] == ["gpu", "t3", "limits"]
    assert all("detail" not in c for c in parsed_check["checks"])

    info_share = run(terminal, "scigethelpers info --no-probes --share")
    parsed_info = json.loads(info_share)
    assert parsed_info["schema"] == "scidesktop.share.info/v1"
    assert "user" not in parsed_info and "home" not in parsed_info
    assert f"/home/{NB_USER}" not in info_share

    preflight_share = run(terminal, "scigethelpers agent preflight --share")
    parsed_preflight = json.loads(preflight_share)
    assert parsed_preflight["schema"] == "scidesktop.share.preflight/v1"
    assert "workspace" not in parsed_preflight
    assert f"/home/{NB_USER}" not in preflight_share


CITE = r"""
modules="${HOME}/.local/share/sciget/modules/smokecat/smoketool"
mkdir -p "${modules}" && echo "whatis(\"smoke\")" > "${modules}/1.2.lua"
echo "package=${LMOD_PACKAGE_PATH:-}"
module use "${HOME}/.local/share/sciget/modules/smokecat" && module load smoketool/1.2
cut -f 1,2 "${HOME}/.local/state/scigethelpers/module-usage.tsv" | tr "\t" "/"
echo "{\"smoketool\": {\"apps\": {\"smoketool 1.2\": {\"version\": \"20260101\", \"exec\": \"\", \"image\": \"smoketool_1.2\"}}, \"categories\": [\"programming\"], \"citation\": \"Smoke, A. (2026). https://doi.org/10.0000/smoke\"}}" > /tmp/apps.json
SCIGETHELPERS_CITE_CATALOGUE_URL=file:///tmp/apps.json scigethelpers cite >/dev/null && grep -c "doi.org/10.0000/smoke" "${HOME}/CITATIONS.md"
"""


def test_loaded_module_is_cited(new_session):
    """In a session of its own, since it writes a module, the usage record
    and CITATIONS.md in the home. The catalogue is a local file: no network."""
    out = run(new_session(), CITE)
    assert out.splitlines() == ["package=/opt/scigethelpers-cli/lmod", "smoketool/1.2", "1"], out


def test_uv_kernel_lifecycle(terminal):
    """uv_lifecycle.py, with Jupyter's Python, in a temporary folder it removes."""
    result = terminal.exec("/opt/conda/bin/python", "-", user=NB_USER, input=UV_LIFECYCLE.read_text())
    out = result.stdout + result.stderr
    assert result.returncode == 0 and "UV_LIFECYCLE_OK" in result.stdout.splitlines(), (
        f"exit {result.returncode}:\n" + "\n".join(out.splitlines()[-15:])
    )
