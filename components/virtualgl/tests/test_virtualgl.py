"""VirtualGL (components/virtualgl) in a login shell of the notebook user, in
the shared session: its commands, its faker libraries and their shared
libraries, a clean preload, its startup hook, and the graphics capability
the NVIDIA runtime needs. No GPU is needed: nothing here renders.
"""
import pytest
from harness.session import docker

FAKERS = ["libdlfaker.so", "libgefaker.so", "libvglfaker.so", "libvglfaker-nodl.so"]


@pytest.mark.parametrize("command, path", [
    pytest.param("vglrun", "/usr/local/bin/vglrun", id="vglrun",
                 marks=pytest.mark.ports("virtualgl-smoke.sh", "vglrun on PATH")),
    pytest.param("vgl-eglinfo", "/usr/local/bin/vgl-eglinfo", id="vgl-eglinfo",
                 marks=pytest.mark.ports("virtualgl-smoke.sh", "vgl-eglinfo on PATH")),
    pytest.param("glxinfo", "/usr/bin/glxinfo", id="glxinfo",
                 marks=pytest.mark.ports("virtualgl-smoke.sh", "glxinfo (mesa-utils) on PATH")),
])
def test_command_on_path(session, command, path):
    found = session.sh(f"command -v {command}").stdout.strip()
    assert found == path, f"{command} is at {found or 'nowhere on PATH'}, not {path}"


@pytest.mark.ports("virtualgl-smoke.sh", "VirtualGL faker libraries present in /usr/lib")
def test_faker_libraries(session):
    """libvglfaker-opencl.so only on amd64. The image's architecture is the one buildx built."""
    arch = docker("image", "inspect", "-f", "{{.Architecture}}", session.ref).stdout.strip()
    libs = FAKERS + (["libvglfaker-opencl.so"] if arch == "amd64" else [])
    run = session.sh(f'for lib in {" ".join(libs)}; do test -r "/usr/lib/${{lib}}" || echo "${{lib}}"; done',
                     login=False)
    assert run.returncode == 0 and not run.stdout.split(), \
        f"not readable in /usr/lib (exit {run.returncode}): {run.stdout.split()} {run.stderr.strip()}"


@pytest.mark.ports("virtualgl-smoke.sh", "VirtualGL libraries and glxspheres64 resolve all shared libs")
def test_shared_libraries_resolve(session):
    run = session.sh("ldd /usr/lib/libvglfaker.so /usr/lib/libdlfaker.so /opt/VirtualGL/bin/glxspheres64 2>&1")
    assert run.returncode == 0 and "not found" not in run.stdout, run.stdout


@pytest.mark.ports("virtualgl-smoke.sh", "vglrun preloads libdlfaker.so and libvglfaker.so cleanly")
def test_preload_is_clean(session):
    run = session.sh("vglrun /bin/true 2>&1")
    assert run.returncode == 0 and "cannot be preloaded" not in run.stdout and "ERROR" not in run.stdout, run.stdout


@pytest.mark.ports("virtualgl-smoke.sh", "VirtualGL EGL startup hook present")
def test_startup_hook(session):
    assert session.sh("test -r /usr/local/bin/before-notebook.d/13-virtualgl-env.sh", login=False).returncode == 0, \
        "no readable /usr/local/bin/before-notebook.d/13-virtualgl-env.sh"


@pytest.mark.ports("virtualgl-smoke.sh", "NVIDIA_DRIVER_CAPABILITIES exposes graphics")
def test_nvidia_capabilities(session):
    out = session.out('printf "nvidia_caps=%s\\n" "${NVIDIA_DRIVER_CAPABILITIES:-}"')
    caps = next((line.split("=", 1)[1] for line in out.splitlines() if line.startswith("nvidia_caps=")), "")
    assert "graphics" in caps, f"NVIDIA_DRIVER_CAPABILITIES={caps!r}"
