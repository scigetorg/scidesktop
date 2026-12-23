"""sciget-microscopy configures only the microscopy catalog: sciget
offers nextpyp and nothing outside it, and mounting CVMFS via legacy
CVMFS_DISABLE=false exposes filtered microscopy modules without foreign
domains."""
import re

from harness.catalog import CatalogChecks
from harness.cvmfs import internal_session, mounted
from harness.probes import server_env

REPOSITORY = "neurodesk.ardc.edu.au"


class TestScigetMicroscopy(CatalogChecks):
    catalog, offered, other = "microscopy", "nextpyp", None
    offered_arm64 = "cellpose"


def test_legacy_cvmfs_disable_false_mounts_filtered_microscopy_modules(ref):
    """A narrowed field desktop started as root with legacy CVMFS_DISABLE=false
    mounts neurodesk.ardc.edu.au, exports SCIDESKTOP_CVMFS_MODE=internal, and
    exposes only microscopy CVMFS modules in Lmod (no neuroimaging leaks)."""
    gen = internal_session(
        ref,
        REPOSITORY,
        "MOUNTING NEURODESK CVMFS IN MICRODESKTOP VIA CVMFS_DISABLE=false",
        mode_env={"CVMFS_DISABLE": "false"},
        env={"SCIDESKTOP_LMOD_CACHE_WARMUP": "no"},
    )
    s = next(gen)
    try:
        found = mounted(s, REPOSITORY)
        assert found is True, found
        assert server_env(s).get("SCIDESKTOP_CVMFS_MODE") == "internal"
        sync = s.sh(
            "for _ in $(seq 1 300); do "
            "if ls ~/.cache/sciget/cvmfs-modules/.state/*/microscopy-*.stamp >/dev/null 2>&1 "
            "&& [ -n \"$(find ~/.cache/sciget/cvmfs-modules/*/microscopy-* -mindepth 2 -maxdepth 2 -type l -print -quit 2>/dev/null)\" ]; "
            "then exit 0; fi; "
            "sleep 1; done; cat ~/.cache/sciget/refresh.log 2>/dev/null || true; exit 1",
            timeout=360,
        )
        assert sync.returncode == 0, f"microscopy CVMFS module view did not sync:\n{(sync.stdout + sync.stderr)[-2000:]}"
        listed = s.sh("module -t avail 2>&1").stdout.splitlines()
        micro = [line for line in listed if re.match(r"[a-z0-9_-]+/[0-9]", line)]
        assert micro, f"no microscopy CVMFS modules listed in Lmod:\n{listed[:50]}"
        foreign = [line for line in listed if re.match(r"(afni|freesurfer|fsl)(_arm64)?/", line)]
        assert not foreign, f"foreign neuroimaging CVMFS modules leaked into microdesktop: {foreign[:5]}"
    finally:
        try:
            next(gen)
        except StopIteration:
            pass
