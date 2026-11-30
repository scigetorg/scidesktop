"""EESSI on CVMFS (components/eessi-cvmfs).

On the shared session (default mode): software.eessi.io is configured,
nothing is mounted when /cvmfs is empty, and eessi-catalog lists the image's
launchers. In a session that mounts software.eessi.io itself (internal mode):
Lmod finds EESSI/2025.06, eessi-launch runs a real EESSI binary as the
notebook user, also from an xfce4-terminal launcher, and JupyterLab registers
the base EESSI launcher tiles (each domain environment's tests check its own).
"""
import json
import re

import pytest
from harness.cvmfs import default_mode, internal_session, mounted
from harness.envs import TERMINAL_WITHOUT_DISABLE_SERVER, servers_info

REPOSITORY = "software.eessi.io"
TILES = ("app-eessi-paraview", "app-eessi-octave", "app-eessi-julia", "app-eessi-r")


@pytest.mark.ports("eessi-cvmfs-smoke.sh", "internal mode includes ${REPOSITORY}",
                   "the client has EESSI's mirrors and key", "the default mode mounts nothing")
def test_repository_is_configured_and_not_mounted(session):
    repositories, config, log = default_mode(session, REPOSITORY)
    assert REPOSITORY in repositories.split(","), f"SCIDESKTOP_CVMFS_REPOSITORIES={repositories}"
    assert any(line.startswith("CVMFS_KEYS_DIR=/etc/cvmfs/keys/eessi.io ") for line in config), config
    assert any(re.match(r"CVMFS_SERVER_URL=.*eessi", line) for line in config), config
    assert any(line.startswith("[cvmfs] /cvmfs is empty") for line in log), log


@pytest.mark.ports("eessi-cvmfs-smoke.sh", "eessi-catalog lists base EESSI launchers")
def test_eessi_catalog_lists_the_base_launchers(session):
    run = session.sh("eessi-catalog")
    assert "ParaView (EESSI)" in run.stdout + run.stderr, run.stdout + run.stderr


@pytest.mark.ports("eessi-cvmfs-smoke.sh", "all xfce4-terminal EESSI desktop launchers pass --disable-server")
def test_terminal_launchers_disable_server(session):
    run = session.exec("bash", "-c", TERMINAL_WITHOUT_DISABLE_SERVER, user=None)
    assert run.returncode == 0 and not (run.stdout + run.stderr).strip(), run.stdout + run.stderr


@pytest.fixture(scope="module")
def eessi(ref):
    yield from internal_session(ref, REPOSITORY,
                                f"MOUNTING {REPOSITORY.upper()}, LOADING EESSI/2025.06 AND EESSI LAUNCHER TILES",
                                env={"SCIDESKTOP_CVMFS_REPOSITORIES": REPOSITORY})


@pytest.mark.ports("eessi-cvmfs-smoke.sh", "${REPOSITORY} mounts in internal mode",
                   "notebook server responded after mounting ${REPOSITORY}")
def test_mounts_in_internal_mode(eessi):
    """The fixture checked the mount, then waited for the notebook server."""
    found = mounted(eessi, REPOSITORY)
    assert found is True, found


@pytest.mark.ports("eessi-cvmfs-smoke.sh", "Lmod discovers EESSI/2025.06 from /cvmfs/software.eessi.io")
def test_lmod_finds_the_eessi_stack(eessi):
    run = eessi.sh("module -t avail EESSI 2>&1")
    assert "EESSI/2025.06" in run.stdout.splitlines(), run.stdout[:1000]


@pytest.mark.ports("eessi-cvmfs-smoke.sh", "eessi-launch --stack 2025.06 executes EESSI R (${r_out})")
def test_eessi_launch_runs_eessi_r(eessi):
    run = eessi.sh("eessi-launch --stack 2025.06 -- R R --version | head -n 1")
    out = run.stdout + run.stderr
    assert re.search(r"^R version ", out, re.M), out[-1000:]


# An EESSI xfce4-terminal launcher keeps its EESSI PATH even when an ordinary
# xfce4-terminal server already runs on the D-Bus session.
TERMINAL = r"""
    set -euo pipefail
    out_file="/tmp/eessi-term-r-$$.txt"
    rm -f "${out_file}"
    Xvfb :77 -screen 0 1024x768x24 >/dev/null 2>&1 &
    xvfb_pid=$!
    term_pid=""
    cleanup_x() {
        [ -n "${term_pid}" ] && kill "${term_pid}" 2>/dev/null || true
        kill "${xvfb_pid}" 2>/dev/null || true
        rm -f "${out_file}"
    }
    trap cleanup_x EXIT
    export DISPLAY=:77
    for _ in $(seq 1 30); do
        [ -S /tmp/.X11-unix/X77 ] && break
        sleep 0.2
    done
    eval "$(/usr/bin/dbus-launch --sh-syntax --exit-with-x11)"
    xfce4-terminal -e "sleep 60" >/dev/null 2>&1 &
    term_pid=$!
    dbus_ready=0
    for _ in $(seq 1 50); do
        if dbus-send --session --dest=org.freedesktop.DBus --type=method_call --print-reply \
            /org/freedesktop/DBus org.freedesktop.DBus.ListNames 2>/dev/null | grep -q "org.xfce.Terminal"; then
            dbus_ready=1
            break
        fi
        sleep 0.2
    done
    [ "${dbus_ready}" -eq 1 ] || { echo "ordinary xfce4-terminal did not claim D-Bus name" >&2; exit 1; }
    exec_line="$(sed -n "s/^Exec=//p" /etc/scidesktop/eessi-apps.d/eessi-r.desktop | head -n 1)"
    case "${exec_line}" in
        *--disable-server*) ;;
        *) echo "missing --disable-server in ${exec_line}" >&2; exit 1 ;;
    esac
    eessi-launch R xfce4-terminal --disable-server -x sh -c "R --version | head -n 1 > \"${out_file}\"" >/dev/null 2>&1 &
    for _ in $(seq 1 60); do
        [ -s "${out_file}" ] && break
        sleep 0.5
    done
    cat "${out_file}"
"""


@pytest.mark.ports("eessi-cvmfs-smoke.sh",
                   "eessi-launch xfce4-terminal --disable-server keeps EESSI R with existing terminal open (${term_out})")
def test_terminal_launcher_keeps_eessi_r(eessi):
    run = eessi.sh(TERMINAL)
    out = run.stdout + run.stderr
    assert re.search(r"^R version ", out, re.M), out[-1000:]


@pytest.mark.ports("eessi-cvmfs-smoke.sh", "JupyterLab launcher registers ${tile}")
@pytest.mark.parametrize("tile", TILES)
def test_launcher_registers_the_tile(eessi, tile):
    assert f'"{tile}"' in servers_info(eessi), f"{tile} not registered"


@pytest.mark.ports("eessi-cvmfs-smoke.sh", "JupyterLab groups EESSI tiles under the explicit EESSI category")
def test_eessi_tiles_are_in_their_category(eessi):
    info = servers_info(eessi)
    servers = json.loads(info)["server_processes"] if info else []
    tiles = [s for s in servers if s["name"].startswith("app-eessi-")]
    assert len(tiles) >= 4 and all(s.get("launcher_entry", {}).get("category") == "EESSI" for s in tiles), \
        [(s["name"], s.get("launcher_entry", {}).get("category")) for s in tiles]
