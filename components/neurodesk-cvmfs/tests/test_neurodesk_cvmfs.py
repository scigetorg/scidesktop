"""The Neurodesk repository on CVMFS (components/neurodesk-cvmfs).

On the shared session (default mode: the platform mounts /cvmfs), nothing is
mounted and the client already knows the repository. In a session that mounts
it itself (internal mode), the notebook user finds, loads and runs a Neurodesk
tool: its container is read from CVMFS and started by Apptainer.
"""
import re
import time

import pytest
from harness.cvmfs import default_mode, internal_session, mounted
from harness.probes import http
from harness.session import docker

REPOSITORY = "neurodesk.ardc.edu.au"

# Why a mount failed: the start hook does not show the client's own message.
# Tries the mount again by hand and asks each mirror for the repository's
# manifest, from inside the container.
DIAGNOSE = f"""
    echo "mount by hand: $(mount -t cvmfs {REPOSITORY} /cvmfs/{REPOSITORY} 2>&1 | tr '\\n' ' ')"
    echo "/dev/fuse: $(ls -l /dev/fuse 2>&1)"
    echo "capabilities: $(grep CapEff /proc/self/status | tr '\\t' ' ')"
    echo "cache: $(df -T /var/lib/cvmfs 2>&1 | tail -n 1)"
    . /etc/cvmfs/config.d/{REPOSITORY}.conf
    for url in ${{CVMFS_SERVER_URL//;/ }}; do
        url="${{url//@fqrn@/{REPOSITORY}}}/.cvmfspublished"
        echo "$(curl -s -o /dev/null -m 15 -w '%{{http_code}} in %{{time_total}}s' "${{url}}") ${{url}}"
    done
"""


@pytest.mark.ports("neurodesk-cvmfs-smoke.sh", "internal mode would mount ${REPOSITORY}",
                   "the client has the repository's mirrors and key", "the default mode mounts nothing")
def test_repository_is_configured_and_not_mounted(session):
    repositories, config, log = default_mode(session, REPOSITORY)
    assert REPOSITORY in repositories.split(","), f"SCIDESKTOP_CVMFS_REPOSITORIES={repositories}"
    assert any(re.match(rf"CVMFS_SERVER_URL=.*/cvmfs/{re.escape(REPOSITORY)}", line) for line in config), config
    assert any(line.startswith("CVMFS_KEYS_DIR=/etc/cvmfs/keys/ardc.edu.au/") for line in config), config
    assert any(line.startswith("[cvmfs] /cvmfs is empty") for line in log), log


@pytest.fixture(scope="module")
def neurodesk(ref):
    yield from internal_session(ref, REPOSITORY, f"MOUNTING {REPOSITORY.upper()} AND LOADING A NEURODESK MODULE. "
                                                 "Only the configuration was checked", diagnose=DIAGNOSE)


@pytest.fixture(scope="module")
def synced(neurodesk):
    """Wait for the background sciget refresh (up to 300 s) and
    cvmfs-domain-modules sync so the filtered neuroimaging CVMFS module view
    contains symlinked modules."""
    run = neurodesk.sh(
        "for _ in $(seq 1 300); do "
        "if ls ~/.cache/sciget/cvmfs-modules/.state/*/neuroimaging-*.stamp >/dev/null 2>&1 "
        "&& [ -n \"$(find ~/.cache/sciget/cvmfs-modules/*/neuroimaging-* -mindepth 2 -maxdepth 2 -type l -print -quit 2>/dev/null)\" ]; "
        "then exit 0; fi; "
        "sleep 1; done; cat ~/.cache/sciget/refresh.log 2>/dev/null || true; exit 1",
        timeout=360,
    )
    assert run.returncode == 0, f"neuroimaging CVMFS module view did not sync:\n{(run.stdout + run.stderr)[-2000:]}"
    return neurodesk


@pytest.fixture(scope="module")
def niimath(synced):
    """The latest niimath module. niimath is small and has no licence terms to
    accept. Neurodesk names a tool's arm64 container <tool>_arm64; the plain
    name is the amd64 one. The image's architecture is the one buildx built."""
    arch = docker("image", "inspect", "-f", "{{.Architecture}}", synced.ref).stdout.strip()
    name = "niimath_arm64" if arch == "arm64" else "niimath"
    module = synced.sh(f'module -t avail {name}/ 2>&1 | grep "^{name}/" | sort -V | tail -n 1').stdout.strip()
    assert module, f"no {name} module to load"
    return module


@pytest.mark.ports("neurodesk-cvmfs-smoke.sh", "${REPOSITORY} mounts in internal mode")
def test_mounts_in_internal_mode(neurodesk):
    """The fixture checked the mount, and diagnosed a failed one."""
    found = mounted(neurodesk, REPOSITORY)
    assert found is True, found


@pytest.mark.ports("neurodesk-cvmfs-smoke.sh", "a terminal lists ${modules} Neurodesk modules")
def test_a_terminal_lists_the_modules(synced):
    """A login shell of the notebook user (a JupyterLab terminal) lists only the
    neuroimaging CVMFS modules by <tool>/<version>, excluding other domains."""
    listed = synced.sh("module -t avail 2>&1").stdout.splitlines()
    modules = sum(1 for line in listed if re.match(r"[a-z0-9_-]*/[0-9]", line))
    assert modules > 100, f"a terminal lists {modules} neuroimaging modules"
    foreign = [line for line in listed if re.match(r"(nextpyp|cellpose)/", line)]
    assert not foreign, f"non-neuroimaging CVMFS modules leaked into Lmod: {foreign[:5]}"


@pytest.mark.ports("neurodesk-cvmfs-smoke.sh", "the Jupyter server's Lmod panel has the Neurodesk module folders")
def test_lmod_panel_has_the_module_folders(synced):
    _, paths = http(synced, "/module/paths", user=None)
    assert re.search(r"cvmfs-modules/[^/]+/neuroimaging-", paths) \
        and f"/cvmfs/{REPOSITORY}/neurodesk-modules/" not in paths, paths[:1000]


@pytest.mark.ports("neurodesk-cvmfs-smoke.sh", "module load ${module} puts niimath on PATH")
def test_module_load_puts_the_tool_on_path(neurodesk, niimath):
    tool = neurodesk.sh(f"{{ module load {niimath} && command -v niimath; }} 2>&1").stdout.strip()
    assert re.fullmatch(rf"/cvmfs/{re.escape(REPOSITORY)}/containers/.*/niimath", tool), tool


@pytest.mark.ports("neurodesk-cvmfs-smoke.sh", "niimath runs from its container: $(grep -m 1 -o 'niimath version v[0-9.]*' <<<\"${ran}\")")
def test_the_tool_runs_from_its_container(neurodesk, niimath):
    run = neurodesk.sh(f"{{ module load {niimath} && timeout 600 niimath; }} 2>&1 | head -n 3", timeout=700)
    assert "niimath version" in run.stdout, run.stdout


def test_internal_mode_configures_prefetch_and_failover(neurodesk):
    """Internal mode writes scidesktop defaults to /etc/cvmfs/default.d/60-scidesktop.conf
    so file-bundle prefetching and runtime failover are active on fresh mounts."""
    cfg = neurodesk.out(f"cvmfs_config showconfig {REPOSITORY}", login=False)
    for expected in (
        "CVMFS_PREFETCH_FILEBUNDLES=yes ",
        "CVMFS_LOW_SPEED_LIMIT=10240 ",
        "CVMFS_TIMEOUT=5 ",
        "CVMFS_TIMEOUT_DIRECT=10 ",
        "CVMFS_MAX_RETRIES=2 ",
        "CVMFS_HOST_RESET_AFTER=1800 ",
    ):
        assert any(line.startswith(expected) for line in cfg.splitlines()), (
            f"missing {expected!r} in cvmfs_config showconfig:\n{cfg}"
        )


def test_lmod_cache_warmup_and_live_local_modules(synced):
    """Background warm-up builds a private CVMFS-only Lmod spider cache after
    catalog sync, while LMOD_SHORT_TIME=86400 keeps newly installed local
    sciget modules immediately visible in both `module avail` and `module spider`."""
    wait = synced.sh(
        "for _ in $(seq 1 180); do "
        "if [ -f ~/.cache/lmod/.warm.stamp ] && find ~/.cache/lmod -maxdepth 1 -name 'spiderT.*' -print -quit | grep -q .; then "
        "exit 0; fi; sleep 1; done; "
        "cat ~/.cache/sciget/refresh.log 2>/dev/null || true; ls -la ~/.cache/lmod 2>/dev/null || true; exit 1",
        timeout=210,
    )
    assert wait.returncode == 0, f"Lmod cache warm-up did not finish:\n{(wait.stdout + wait.stderr)[-2000:]}"
    mode = synced.out("stat -c '%a' ~/.cache/lmod", login=False).strip()
    assert mode == "700", f"expected 700 on ~/.cache/lmod, got {mode}"

    before_dl = int(synced.out(f"getfattr --only-values -n user.ndownload /cvmfs/{REPOSITORY}", login=False).strip())
    avail = synced.sh("module avail 2>&1")
    after_dl = int(synced.out(f"getfattr --only-values -n user.ndownload /cvmfs/{REPOSITORY}", login=False).strip())
    assert avail.returncode == 0 and after_dl == before_dl, (
        f"expected warm `module avail` to read spider cache with 0 CVMFS downloads "
        f"(before={before_dl}, after={after_dl})"
    )

    # A local sciget module added after warm-up must appear immediately in both
    # `module avail` and `module spider` without rebuilding ~/.cache/lmod.
    probe = synced.sh(
        "local_mod=~/.local/share/sciget/modules/neuroimaging/localprobe; "
        "mkdir -p \"$local_mod\"; "
        "trap 'rm -rf \"$local_mod\"' EXIT; "
        "printf 'whatis(\"local probe\")\\n' > \"$local_mod/9.9.9.lua\"; "
        "module avail localprobe 2>&1 | grep -q 'localprobe/9\\.9\\.9' && "
        "module spider localprobe 2>&1 | grep -q 'localprobe/9\\.9\\.9'",
    )
    assert probe.returncode == 0, f"new local module hidden by Lmod cache:\n{probe.stdout}\n{probe.stderr}"


def test_filebundle_prefetch_populates_cold_cache(ref):
    """On a fresh cold-cache internal mount, opening the published FSL 6.0.7.23
    startup trigger prefetches untouched dependencies when CVMFS_PREFETCH_FILEBUNDLES=yes
    and leaves them cold when CVMFS_PREFETCH_FILEBUNDLES=no."""
    trigger = f"/cvmfs/{REPOSITORY}/containers/fsl_6.0.7.23_20261013/.neurodesk-startup"
    sibling = f"/cvmfs/{REPOSITORY}/containers/fsl_6.0.7.23_20261013/container_runtime.sh"
    dep = f"/cvmfs/{REPOSITORY}/containers/fsl_6.0.7.23_20261013/fsl_6.0.7.23_20261013.simg/etc/ld.so.cache"

    base_env = {
        "SCIDESKTOP_SCIGET_REFRESH": "no",
        "SCIDESKTOP_LMOD_CACHE_WARMUP": "no",
        "SCIDESKTOP_CVMFS_REPOSITORIES": REPOSITORY,
    }

    # 1. Enabled (default): opening ONLY the trigger pulls the untouched dep into cache.
    gen_on = internal_session(
        ref, REPOSITORY, "VERIFYING CVMFS FILE-BUNDLE PREFETCHING (ENABLED)",
        env=base_env, diagnose=DIAGNOSE,
    )
    s_on = next(gen_on)
    try:
        if s_on.sh(f"test -f {trigger}", login=False).returncode != 0:
            pytest.skip(f"published trigger {trigger} not present on CVMFS")
        assert s_on.out(f"getfattr --only-values -n user.bundle_trigger {trigger}", login=False).strip() == "1"
        assert s_on.out(f"getfattr --only-values -n user.bundle_trigger {sibling}", login=False).strip() == "0"
        lhash_before = s_on.out(f"getfattr --only-values -n user.lhash {dep}", login=False).strip()
        assert lhash_before == "Not in cache", f"dependency already cached before trigger: {lhash_before}"
        dl_before = int(s_on.out(f"getfattr --only-values -n user.ndownload /cvmfs/{REPOSITORY}", login=False).strip())

        assert s_on.sh(f"head -c 1 {trigger} >/dev/null", login=False).returncode == 0

        lhash_after = lhash_before
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            lhash_after = s_on.out(f"getfattr --only-values -n user.lhash {dep}", login=False).strip()
            if re.fullmatch(r"[0-9a-f]{40}", lhash_after):
                break
            time.sleep(0.5)
        dl_after = int(s_on.out(f"getfattr --only-values -n user.ndownload /cvmfs/{REPOSITORY}", login=False).strip())
        assert re.fullmatch(r"[0-9a-f]{40}", lhash_after), (
            f"untouched dependency was not prefetched (lhash={lhash_after!r}, "
            f"ndownload {dl_before}->{dl_after})"
        )
        assert dl_after - dl_before >= 50, f"expected bulk prefetch downloads, got {dl_before}->{dl_after}"
    finally:
        try:
            next(gen_on)
        except StopIteration:
            pass

    # 2. Control (disabled): opening ONLY the trigger leaves the untouched dep cold.
    gen_off = internal_session(
        ref, REPOSITORY, "VERIFYING CVMFS FILE-BUNDLE PREFETCHING (DISABLED CONTROL)",
        env={**base_env, "CVMFS_PREFETCH_FILEBUNDLES": "no"}, diagnose=DIAGNOSE,
    )
    s_off = next(gen_off)
    try:
        assert s_off.out(f"getfattr --only-values -n user.lhash {dep}", login=False).strip() == "Not in cache"
        dl_before = int(s_off.out(f"getfattr --only-values -n user.ndownload /cvmfs/{REPOSITORY}", login=False).strip())
        assert s_off.sh(f"head -c 1 {trigger} >/dev/null", login=False).returncode == 0
        time.sleep(3)
        lhash_after = s_off.out(f"getfattr --only-values -n user.lhash {dep}", login=False).strip()
        dl_after = int(s_off.out(f"getfattr --only-values -n user.ndownload /cvmfs/{REPOSITORY}", login=False).strip())
        assert lhash_after == "Not in cache", f"dep should stay cold when prefetch is off, got {lhash_after!r}"
        assert dl_after - dl_before < 10, f"unexpected downloads with prefetch off: {dl_before}->{dl_after}"
    finally:
        try:
            next(gen_off)
        except StopIteration:
            pass
