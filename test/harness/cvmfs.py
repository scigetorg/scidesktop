"""A CVMFS repository as a component configures it (components/*-cvmfs/tests/).

The default session leaves /cvmfs to the platform (external mode) and mounts
nothing. internal_session() starts one that mounts the repository itself,
with what docs/operator-runbook.md says internal mode needs. That needs
/dev/fuse on the host and the network to the repository's mirrors; where the
host has no /dev/fuse, or SMOKE_CVMFS_MOUNT is not 1, the tests that need the
mount are skipped and say NOT TESTED in capitals.
"""
import os
import re
import stat

import pytest
from harness.probes import server_env
from harness.session import Session


def mount_unavailable(what):
    """Why the mount cannot be tried here, as the NOT TESTED note; None if it can."""
    setting = os.environ.get("SMOKE_CVMFS_MOUNT") or "1"
    if setting != "1":
        return f"NOT TESTED: {what}. SMOKE_CVMFS_MOUNT={setting} turned the mount off."
    if not (os.path.exists("/dev/fuse") and stat.S_ISCHR(os.stat("/dev/fuse").st_mode)):
        return f"NOT TESTED: {what}. THIS HOST HAS NO /dev/fuse, SO A CONTAINER CANNOT MOUNT CVMFS."
    return None


def default_mode(s, repository):
    """In a session started in the default mode: (the repositories internal
    mode would mount, the client's configuration of the repository, the
    session's [cvmfs] log lines)."""
    repositories = server_env(s).get("SCIDESKTOP_CVMFS_REPOSITORIES", "")
    config = s.out(f"cvmfs_config showconfig {repository} | grep -E '^CVMFS_(SERVER_URL|KEYS_DIR)='", login=False)
    log = [line for line in s.logs().splitlines() if line.startswith("[cvmfs]")]
    return repositories, config.splitlines(), log


def internal_session(ref, what, env=None):
    """A session that mounts its repositories at start: root start, SYS_ADMIN,
    /dev/fuse, seccomp and AppArmor relaxed (Apptainer needs them too to run
    a tool) and a low open-file limit, as some container runtimes set. The
    mount comes before the notebook server, so the wait is the script's 180 s
    for the mount and 120 s for the server. For a module-scoped fixture."""
    reason = mount_unavailable(what)
    if reason:
        pytest.skip(reason)
    s = Session(ref, user="root", env={"SCIDESKTOP_CVMFS_MODE": "internal", **(env or {})},
                options=["--cap-add", "SYS_ADMIN", "--device", "/dev/fuse", "--ulimit", "nofile=1024:4096",
                         "--security-opt", "apparmor=unconfined", "--security-opt", "seccomp=unconfined"])
    try:
        yield s.run(timeout=300)
    finally:
        s.remove()


def mounted(s, repository):
    """Whether start.sh mounted the repository; its [cvmfs] log lines if not."""
    log = s.logs()
    if re.search(rf"^\[cvmfs\] mounted {re.escape(repository)}$", log, re.M):
        return True
    return "\n".join(line for line in log.splitlines() if line.startswith("[cvmfs]"))
