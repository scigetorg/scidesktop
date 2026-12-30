"""The Neurodesk repository on CVMFS (components/neurodesk-cvmfs).

On the shared session (default mode: the platform mounts /cvmfs), nothing is
mounted and the client already knows the repository. In a session that mounts
it itself (internal mode), the notebook user finds, loads and runs a Neurodesk
tool: its container is read from CVMFS and started by Apptainer.
"""
import json
import re
import shlex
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


def active_catalogs(s):
    """Active catalog names in /etc/sciget/catalogs.json backed by REPOSITORY."""
    root = f"/cvmfs/{REPOSITORY}"
    raw = s.out("cat /etc/sciget/catalogs.json", login=False)
    return [
        c["name"] for c in json.loads(raw)
        if c.get("use", True) and c.get("name")
        and ((c.get("dir") or "") == root or (c.get("dir") or "").startswith(f"{root}/"))
    ]


@pytest.fixture(scope="module")
def synced(neurodesk):
    """Wait for the background sciget refresh (up to 300 s) and
    cvmfs-domain-modules sync so the primary active CVMFS catalog view
    contains symlinked modules."""
    cats = active_catalogs(neurodesk)
    assert cats, "no active Neurodesk CVMFS catalogs in /etc/sciget/catalogs.json"
    primary = "neuroimaging" if "neuroimaging" in cats else cats[0]
    q_primary = shlex.quote(primary)
    run = neurodesk.sh(
        "for _ in $(seq 1 300); do "
        f"if ls ~/.cache/sciget/cvmfs-modules/.state/*/{q_primary}-*.stamp >/dev/null 2>&1 "
        f"&& [ -n \"$(find ~/.cache/sciget/cvmfs-modules/*/{q_primary}-* -mindepth 2 -maxdepth 2 -type l -print -quit 2>/dev/null)\" ]; "
        "then exit 0; fi; "
        "sleep 1; done; cat ~/.cache/sciget/refresh.log 2>/dev/null || true; exit 1",
        timeout=360,
    )
    assert run.returncode == 0, f"{primary} CVMFS module view did not sync:\n{(run.stdout + run.stderr)[-2000:]}"
    return neurodesk


@pytest.fixture(scope="module")
def niimath(synced):
    """The latest niimath module. niimath is small and has no licence terms to
    accept. Neurodesk names a tool's arm64 container <tool>_arm64; the plain
    name is the amd64 one. The image's architecture is the one buildx built."""
    if "neuroimaging" not in active_catalogs(synced):
        pytest.skip("image does not include the neuroimaging catalog")
    arch = docker("image", "inspect", "-f", "{{.Architecture}}", synced.ref).stdout.strip()
    name = "niimath_arm64" if arch == "arm64" else "niimath"
    module = synced.sh(f'module -t avail {name}/ 2>&1 | grep "^{name}/" | sort -V | tail -n 1').stdout.strip()
    assert module, f"no {name} module to load"
    return module


def test_mounts_in_internal_mode(neurodesk):
    """The fixture checked the mount, and diagnosed a failed one."""
    found = mounted(neurodesk, REPOSITORY)
    assert found is True, found


def test_a_terminal_lists_the_modules(synced):
    """A login shell of the notebook user (a JupyterLab terminal) lists the
    active catalog(s)' CVMFS modules by <tool>/<version>, excluding disabled domains."""
    cats = active_catalogs(synced)
    listed = synced.sh("module -t avail 2>&1").stdout.splitlines()
    modules = sum(1 for line in listed if re.match(r"[a-z0-9_-]*/[0-9]", line))
    minimum = 100 if "neuroimaging" in cats else 1
    assert modules >= minimum, f"a terminal lists {modules} modules for {cats}"
    if "microscopy" not in cats:
        foreign = [line for line in listed if re.match(r"(nextpyp|cellpose)(_arm64)?/", line)]
        assert not foreign, f"non-active CVMFS modules leaked into Lmod: {foreign[:5]}"


def test_lmod_panel_has_the_module_folders(synced):
    cats = active_catalogs(synced)
    primary = "neuroimaging" if "neuroimaging" in cats else cats[0]
    _, paths = http(synced, "/module/paths", user=None)
    assert re.search(rf"cvmfs-modules/[^/]+/{re.escape(primary)}-", paths) \
        and f"/cvmfs/{REPOSITORY}/neurodesk-modules/" not in paths, paths[:1000]


def test_module_load_puts_the_tool_on_path(neurodesk, niimath):
    tool = neurodesk.sh(f"{{ module load {niimath} && command -v niimath; }} 2>&1").stdout.strip()
    assert re.fullmatch(rf"/cvmfs/{re.escape(REPOSITORY)}/containers/.*/niimath", tool), tool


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
    catalog sync, `module avail` actually reads that cache (verified via
    LMOD_TRACING), and LMOD_SHORT_TIME=86400 keeps newly installed local sciget
    modules immediately visible in `module avail`, `module spider`, and the
    running Jupyter server's `/module/modules` endpoint."""
    wait = synced.sh(
        "for _ in $(seq 1 600); do "
        "if [ -f ~/.cache/lmod/.scidesktop-warmup/.warm.stamp ] "
        "&& find ~/.cache/lmod -maxdepth 1 -type f -name 'spiderT.*.lua' -print -quit | grep -q .; then "
        "exit 0; fi; sleep 1; done; "
        "cat ~/.cache/sciget/refresh.log 2>/dev/null || true; ls -la ~/.cache/lmod 2>/dev/null || true; exit 1",
        timeout=630,
    )
    assert wait.returncode == 0, f"Lmod cache warm-up did not finish:\n{(wait.stdout + wait.stderr)[-2000:]}"
    mode = synced.out("stat -c '%a' ~/.cache/lmod/.scidesktop-warmup", login=False).strip()
    assert mode == "700", f"expected 700 on ~/.cache/lmod/.scidesktop-warmup, got {mode}"

    trace = synced.sh("LMOD_TRACING=yes module avail 2>&1")
    assert trace.returncode == 0, trace.stdout[-2000:]
    assert re.search(r"Using Cache file: .*\.cache/lmod/spiderT\.", trace.stdout), (
        f"expected `module avail` to read the user spider cache:\n{trace.stdout[:2000]}"
    )
    assert not re.search(r"Full spider search on .*cvmfs-modules", trace.stdout), (
        f"`module avail` fell back to a full CVMFS spider walk:\n{trace.stdout[:2000]}"
    )

    # A local sciget module added after warm-up must appear immediately in
    # `module avail`, `module spider`, and the live Jupyter Lmod panel.
    cats = active_catalogs(synced)
    primary = "neuroimaging" if "neuroimaging" in cats else cats[0]
    local_mod = f"~/.local/share/sciget/modules/{primary}/localprobe"
    try:
        probe = synced.sh(
            f"mkdir -p {local_mod} && "
            f"printf 'whatis(\"local probe\")\\n' > {local_mod}/9.9.9.lua && "
            "module avail localprobe 2>&1 | grep -q 'localprobe/9\\.9\\.9' && "
            "module spider localprobe 2>&1 | grep -q 'localprobe/9\\.9\\.9'",
        )
        assert probe.returncode == 0, f"new local module hidden by Lmod cache:\n{probe.stdout}\n{probe.stderr}"
        _, modules_json = http(synced, "/module/modules", user=None)
        assert "localprobe/9.9.9" in modules_json, f"localprobe/9.9.9 missing from /module/modules: {modules_json[:1000]}"
    finally:
        synced.sh(f"rm -rf {local_mod}", login=False)


def test_filebundle_prefetch_populates_cold_cache(ref):
    """On a fresh cold-cache internal mount, opening the published FSL
    startup trigger prefetches untouched dependencies from its published bundle
    manifest (matching their catalog hashes) when CVMFS_PREFETCH_FILEBUNDLES=yes
    and leaves them cold when CVMFS_PREFETCH_FILEBUNDLES=no."""
    container = "fsl_6.0.7.24_20261202"
    container_dir = f"/cvmfs/{REPOSITORY}/containers/{container}"
    trigger = f"{container_dir}/.neurodesk-startup"
    bundle = f"{container_dir}/.cvmfsbundle-.neurodesk-startup"
    sibling = f"{container_dir}/container_runtime.sh"
    simg_prefix = f"/containers/{container}/{container}.simg/"

    def xattr(session, attr, path):
        # First lookup inside a nested container catalog (e.g. FSL's SQLite
        # catalog) on a cold CI mount can take tens of seconds; bound at 90 s.
        return session.out(
            f"timeout 90 getfattr --only-values -n {shlex.quote(attr)} {shlex.quote(path)}",
            login=False,
        ).strip()

    base_env = {
        "SCIDESKTOP_SCIGET_REFRESH": "no",
        "SCIDESKTOP_LMOD_CACHE_WARMUP": "no",
        "SCIDESKTOP_CVMFS_REPOSITORIES": REPOSITORY,
    }

    # 1. Enabled (default): opening ONLY the trigger pulls untouched deps into cache.
    gen_on = internal_session(
        ref, REPOSITORY, "VERIFYING CVMFS FILE-BUNDLE PREFETCHING (ENABLED)",
        env=base_env, diagnose=DIAGNOSE,
    )
    s_on = next(gen_on)
    try:
        if s_on.sh(f"test -f {trigger} && test -f {bundle}", login=False).returncode != 0:
            pytest.skip(f"NOT TESTED: CVMFS FILE-BUNDLE PREFETCHING. Published trigger/bundle {trigger} is absent on CVMFS.")
        assert xattr(s_on, "user.bundle_trigger", trigger) == "1"
        assert xattr(s_on, "user.bundle_trigger", sibling) == "0"
        assert xattr(s_on, "user.bundle_trigger", bundle) == "0"

        manifest = json.loads(s_on.out(f"timeout 90 cat {shlex.quote(bundle)}", login=False))
        assert manifest.get("name") == "CVMFS_BUNDLE", f"unexpected bundle manifest: {manifest.get('name')!r}"
        simg_deps = list(dict.fromkeys(
            f"/cvmfs/{REPOSITORY}{entry}"
            for entry in manifest.get("dependencies", [])
            if isinstance(entry, str) and entry.startswith(simg_prefix) and "/../" not in entry and not entry.endswith("/..")
        ))
        assert len(simg_deps) >= 2, f"expected >=2 .simg dependencies in {bundle}, got {len(simg_deps)}"
        # Probe an early dependency (preferring etc/ld.so.cache) and the final
        # dependency in the bundle so a truncated manifest or pipe-limit cut-off fails.
        ld_cache = f"/cvmfs/{REPOSITORY}{simg_prefix}etc/ld.so.cache"
        first_dep = ld_cache if ld_cache in simg_deps else simg_deps[0]
        last_dep = next(dep for dep in reversed(simg_deps) if dep != first_dep)
        deps = (first_dep, last_dep)

        expected_hashes = {dep: xattr(s_on, "user.hash", dep) for dep in deps}
        for dep, expected in expected_hashes.items():
            assert re.fullmatch(r"[0-9a-f]{40}", expected), f"unexpected catalog hash for {dep}: {expected!r}"
            lhash_before = xattr(s_on, "user.lhash", dep)
            assert lhash_before == "Not in cache", f"dependency already cached before trigger: {dep}={lhash_before}"
        dl_before = int(xattr(s_on, "user.ndownload", f"/cvmfs/{REPOSITORY}"))

        assert s_on.sh(f"head -c 1 {trigger} >/dev/null", login=False).returncode == 0

        deadline = time.monotonic() + 120
        lhashes = {}
        while time.monotonic() < deadline:
            lhashes = {dep: xattr(s_on, "user.lhash", dep) for dep in deps}
            if all(lhashes[dep] == expected_hashes[dep] for dep in deps):
                break
            time.sleep(0.5)
        dl_after = int(xattr(s_on, "user.ndownload", f"/cvmfs/{REPOSITORY}"))
        for dep in deps:
            assert lhashes.get(dep) == expected_hashes[dep], (
                f"untouched dependency was not prefetched: {dep} got {lhashes.get(dep)!r}, "
                f"expected {expected_hashes[dep]!r} (ndownload {dl_before}->{dl_after})"
            )
        assert dl_after > dl_before, f"expected prefetch downloads, got {dl_before}->{dl_after}"
    finally:
        try:
            next(gen_on)
        except StopIteration:
            pass

    # 2. Control (disabled): opening ONLY the trigger leaves untouched deps cold.
    gen_off = internal_session(
        ref, REPOSITORY, "VERIFYING CVMFS FILE-BUNDLE PREFETCHING (DISABLED CONTROL)",
        env={**base_env, "CVMFS_PREFETCH_FILEBUNDLES": "no"}, diagnose=DIAGNOSE,
    )
    s_off = next(gen_off)
    try:
        for dep in deps:
            assert xattr(s_off, "user.lhash", dep) == "Not in cache"
        dl_before = int(xattr(s_off, "user.ndownload", f"/cvmfs/{REPOSITORY}"))
        assert s_off.sh(f"head -c 1 {trigger} >/dev/null", login=False).returncode == 0
        time.sleep(5)
        dl_after = int(xattr(s_off, "user.ndownload", f"/cvmfs/{REPOSITORY}"))
        for dep in deps:
            lhash_after = xattr(s_off, "user.lhash", dep)
            assert lhash_after == "Not in cache", f"dep should stay cold when prefetch is off: {dep}={lhash_after!r}"
        assert dl_after - dl_before < 10, f"unexpected downloads with prefetch off: {dl_before}->{dl_after}"
    finally:
        try:
            next(gen_off)
        except StopIteration:
            pass
