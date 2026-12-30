"""Runtime integration tests for deploy/seccomp-apptainer.json and deploy/apparmor-scidesktop.

Verifies that real scidesktop containers launched with the shipped hardening
profiles (`--cap-drop ALL --security-opt no-new-privileges:true`, seccomp, and
AppArmor where supported by the host kernel) both:
1. Run JupyterLab, the Selkies/Xvfb/IceWM/PipeWire desktop, Slurm, and
   unprivileged Apptainer containers (sandbox, overlay, --contain/--net,
   --pid --no-init --no-mount proc, --underlay, and SIF via /dev/fuse when
   available), and
2. Actively deny blocked syscalls, restricted socket families/protocols,
   TIOCSTI ioctl, disallowed mount filesystem types, and sensitive /proc and
   /sys interfaces (including inside unprivileged user/mount/network
   namespaces).
"""
import os
from pathlib import Path
import shutil
import subprocess

import pytest
from harness.probes import external_ports, http, jupyter_pid_has_no_new_privs
from harness.session import Session, docker

ROOT = Path(__file__).resolve().parent.parent.parent
SECCOMP_PROFILE = ROOT / "deploy" / "seccomp-apptainer.json"
APPARMOR_PROFILE = ROOT / "deploy" / "apparmor-scidesktop"
APPARMOR_PROFILE_NAME = "scidesktop-apptainer"

# Pinned alpine:3.22 multi-arch digest (same mirror/digest as test_smoke.py).
ALPINE = (
    os.environ.get("SMOKE_ALPINE")
    or "mirror.gcr.io/library/alpine@sha256:49340b346798875b5592e5d420241f2f9cfba5f47e62ebb1446a1b34734e898f"
)
WARNING = "/tmp/.scidesktop-containers-unavailable"

needs_apptainer_pull = pytest.mark.skipif(
    (os.environ.get("SMOKE_APPTAINER") or "1") != "1",
    reason="SMOKE_APPTAINER=0",
)

# Verified against Linux <asm/unistd_64.h> (x86_64) and <asm-generic/unistd.h> (aarch64).
BLOCKED_SYSCALLS = {
    "x86_64": {
        "io_uring_setup": 425,
        "bpf": 321,
        "userfaultfd": 323,
        "kexec_load": 246,
        "kexec_file_load": 320,
        "open_by_handle_at": 304,
        "name_to_handle_at": 303,
        "perf_event_open": 298,
        "ptrace": 101,
        "keyctl": 250,
        "add_key": 248,
        "request_key": 249,
        "init_module": 175,
        "finit_module": 313,
        "delete_module": 176,
        "reboot": 169,
        "swapon": 167,
        "swapoff": 168,
        "modify_ldt": 154,
        "adjtimex": 159,
        "clock_adjtime": 305,
        "fanotify_init": 300,
        "fanotify_mark": 301,
        "remap_file_pages": 216,
        "memfd_secret": 447,
        "pidfd_getfd": 438,
        "setdomainname": 171,
    },
    "aarch64": {
        "io_uring_setup": 425,
        "bpf": 280,
        "userfaultfd": 282,
        "kexec_load": 104,
        "kexec_file_load": 294,
        "open_by_handle_at": 265,
        "name_to_handle_at": 264,
        "perf_event_open": 241,
        "ptrace": 117,
        "keyctl": 219,
        "add_key": 217,
        "request_key": 218,
        "init_module": 105,
        "finit_module": 273,
        "delete_module": 106,
        "reboot": 142,
        "swapon": 224,
        "swapoff": 225,
        "adjtimex": 171,
        "clock_adjtime": 266,
        "fanotify_init": 262,
        "fanotify_mark": 263,
        "remap_file_pages": 234,
        "memfd_secret": 447,
        "pidfd_getfd": 438,
        "setdomainname": 162,
    },
}

SECCOMP_PROBE_PY = r"""
import array
import ctypes
import errno
import fcntl
import json
import os
import platform
import socket
import sys
import termios

blocked_by_arch = json.loads(sys.argv[1])
arch = platform.machine()
assert arch in blocked_by_arch, f"unsupported arch: {arch}"
libc = ctypes.CDLL(None, use_errno=True)

# 1. Required sockets, socketpair, ioctl, pidfd_open, memfd_create succeed.
for fam, typ, proto in [
    (socket.AF_UNIX, socket.SOCK_STREAM, 0),
    (socket.AF_UNIX, socket.SOCK_DGRAM, 0),
    (socket.AF_UNIX, socket.SOCK_SEQPACKET, 0),
    (socket.AF_INET, socket.SOCK_STREAM, 0),
    (socket.AF_INET, socket.SOCK_DGRAM, 0),
    (socket.AF_INET6, socket.SOCK_STREAM, 0),
    (socket.AF_INET6, socket.SOCK_DGRAM, 0),
    (socket.AF_NETLINK, socket.SOCK_RAW, 0),     # NETLINK_ROUTE
    (socket.AF_NETLINK, socket.SOCK_DGRAM, 4),   # NETLINK_SOCK_DIAG
    (socket.AF_NETLINK, socket.SOCK_DGRAM, 15),  # NETLINK_KOBJECT_UEVENT
]:
    s = socket.socket(fam, typ, proto)
    s.close()

sp1, sp2 = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
sp1.close()
sp2.close()

r_fd, w_fd = os.pipe()
try:
    buf = array.array("i", [0])
    fcntl.ioctl(r_fd, termios.FIONREAD, buf)
finally:
    os.close(r_fd)
    os.close(w_fd)

libc.syscall.restype = ctypes.c_long
# __NR_pidfd_open is 434 on both x86_64 and aarch64.
ctypes.set_errno(0)
pfd = libc.syscall(ctypes.c_long(434), ctypes.c_int(os.getpid()), ctypes.c_uint(0))
assert pfd >= 0, f"pidfd_open failed: rc={pfd} err={ctypes.get_errno()}"
os.close(pfd)

# __NR_memfd_create is 319 on x86_64 and 279 on aarch64.
memfd_nr = 319 if arch == "x86_64" else 279
ctypes.set_errno(0)
mfd = libc.syscall(ctypes.c_long(memfd_nr), ctypes.c_char_p(b"seccomp-smoke"), ctypes.c_uint(0))
assert mfd >= 0, f"memfd_create failed: rc={mfd} err={ctypes.get_errno()}"
os.close(mfd)

# 2. Disallowed socket families/types/protocols are denied with EPERM.
for label, fam, typ, proto in [
    ("AF_PACKET", 17, socket.SOCK_RAW, 0),
    ("AF_INET_RAW", socket.AF_INET, socket.SOCK_RAW, 1),
    ("AF_INET6_RAW", socket.AF_INET6, socket.SOCK_RAW, 58),
    ("NETLINK_NETFILTER", socket.AF_NETLINK, socket.SOCK_RAW, 12),
    ("NETLINK_XFRM", socket.AF_NETLINK, socket.SOCK_RAW, 6),
    ("NETLINK_AUDIT", socket.AF_NETLINK, socket.SOCK_RAW, 9),
    ("AF_ALG", 38, socket.SOCK_SEQPACKET, 0),
    ("AF_VSOCK", 40, socket.SOCK_STREAM, 0),
    ("AF_TIPC", 30, socket.SOCK_RDM, 0),
    ("AF_CAN", 29, socket.SOCK_RAW, 1),
]:
    try:
        s = socket.socket(fam, typ, proto)
        s.close()
        raise AssertionError(f"{label} unexpectedly succeeded")
    except OSError as exc:
        assert exc.errno == errno.EPERM, f"{label}: expected EPERM, got {exc}"

# 3. TIOCSTI ioctl is denied with EPERM before reaching the TTY layer, both
#    for plain 0x5412 and with non-zero upper 32 bits (0x100005412), while a
#    sign-extended valid ioctl still reaches the kernel cleanly.
ioctl_nr = 16 if arch == "x86_64" else 29
for req in (termios.TIOCSTI, 0x100000000 | termios.TIOCSTI):
    ctypes.set_errno(0)
    rc = libc.syscall(ctypes.c_long(ioctl_nr), ctypes.c_int(0), ctypes.c_ulong(req), ctypes.c_char_p(b"x"))
    err = ctypes.get_errno()
    assert rc == -1 and err == errno.EPERM, f"TIOCSTI {hex(req)}: rc={rc} err={err}"

r_fd2, w_fd2 = os.pipe()
try:
    buf2 = ctypes.c_int(0)
    ctypes.set_errno(0)
    rc = libc.syscall(
        ctypes.c_long(ioctl_nr),
        ctypes.c_int(r_fd2),
        ctypes.c_ulong(0xFFFFFFFF00000000 | termios.FIONREAD),
        ctypes.byref(buf2),
    )
    assert rc == 0, f"sign-extended FIONREAD failed: rc={rc} err={ctypes.get_errno()}"
finally:
    os.close(r_fd2)
    os.close(w_fd2)

# 4. Every blocked syscall fails with EPERM from seccomp before kernel validation.
for name, nr in sorted(blocked_by_arch[arch].items()):
    ctypes.set_errno(0)
    rc = libc.syscall(ctypes.c_long(nr), 0, 0, 0, 0, 0, 0)
    err = ctypes.get_errno()
    assert rc == -1 and err == errno.EPERM, f"{name} (nr={nr}): expected EPERM, got rc={rc} err={err}"

# 5. On x86_64, verify the legacy 32-bit int 0x80 socketcall multiplexer
#    cannot bypass the socket family/type/protocol filters.
if arch == "x86_64":
    import mmap as _mmap
    import struct as _struct

    MAP_PRIVATE = 0x02
    MAP_ANONYMOUS = 0x20
    MAP_32BIT = 0x40
    PROT_RWX = _mmap.PROT_READ | _mmap.PROT_WRITE | _mmap.PROT_EXEC
    libc.mmap.argtypes = [
        ctypes.c_void_p, ctypes.c_size_t, ctypes.c_int,
        ctypes.c_int, ctypes.c_int, ctypes.c_long,
    ]
    libc.mmap.restype = ctypes.c_void_p
    libc.munmap.argtypes = [ctypes.c_void_p, ctypes.c_size_t]
    libc.munmap.restype = ctypes.c_int

    page = libc.mmap(None, 4096, PROT_RWX, MAP_PRIVATE | MAP_ANONYMOUS | MAP_32BIT, -1, 0)
    assert page and page != ctypes.c_void_p(-1).value, f"MAP_32BIT mmap failed: {ctypes.get_errno()}"
    try:
        # push rbx; mov eax, 102 (__NR_socketcall); mov ebx, 1 (SYS_SOCKET);
        # mov ecx, edi; int 0x80; pop rbx; ret
        code = bytes([0x53, 0xB8, 0x66, 0x00, 0x00, 0x00, 0xBB, 0x01, 0x00, 0x00, 0x00, 0x89, 0xF9, 0xCD, 0x80, 0x5B, 0xC3])
        ctypes.memmove(page, code, len(code))
        args_addr = page + 64
        # AF_ALG (38), SOCK_SEQPACKET (5), 0
        ctypes.memmove(args_addr, _struct.pack("<III", 38, 5, 0), 12)
        fn = ctypes.CFUNCTYPE(ctypes.c_int32, ctypes.c_uint32)(page)
        rc = fn(args_addr)
        if rc >= 0:
            os.close(rc)
            raise AssertionError(f"int 0x80 socketcall(AF_ALG) unexpectedly returned fd {rc}")
        assert rc in (-errno.ENOSYS, -errno.EPERM), f"int 0x80 socketcall(AF_ALG): expected -ENOSYS/-EPERM, got {rc}"
    finally:
        libc.munmap(page, 4096)

print("SECCOMP_PROBE_OK")
"""

USERNS_NET_DENY_PY = r"""
import errno
import socket

for label, fam, typ, proto in [
    ("AF_PACKET", 17, socket.SOCK_RAW, 0),
    ("AF_INET_RAW", socket.AF_INET, socket.SOCK_RAW, 1),
    ("NETLINK_NETFILTER", socket.AF_NETLINK, socket.SOCK_RAW, 12),
    ("AF_ALG", 38, socket.SOCK_SEQPACKET, 0),
]:
    try:
        s = socket.socket(fam, typ, proto)
        s.close()
        raise AssertionError(f"{label} unexpectedly succeeded inside user+netns")
    except OSError as exc:
        assert exc.errno in (errno.EPERM, errno.EACCES), f"{label}: expected EPERM/EACCES, got {exc}"
print("USERNS_NET_DENY_OK")
"""

APPARMOR_DENY_PY = r"""
import ctypes
import errno
import os
import tempfile

# 1. Sensitive /proc files must not be readable.
proc_checked = 0
for path in (
    "/proc/kcore",
    "/proc/kmsg",
    "/proc/kallsyms",
    "/proc/keys",
    "/proc/key-users",
    "/proc/sched_debug",
    "/proc/vmallocinfo",
    "/proc/iomem",
    "/proc/sysrq-trigger",
):
    if not os.path.exists(path):
        continue
    proc_checked += 1
    try:
        with open(path, "rb") as fh:
            fh.read(1)
        raise AssertionError(f"unexpectedly read {path}")
    except OSError as exc:
        assert exc.errno in (errno.EACCES, errno.EPERM), f"{path}: expected EACCES/EPERM, got {exc}"
assert proc_checked > 0, "none of the expected /proc paths existed to verify"

# 2. Sensitive /sys directories must not be listable/readable.
sys_checked = 0
for path in (
    "/sys/kernel/security",
    "/sys/kernel/debug",
    "/sys/kernel/tracing",
    "/sys/firmware",
    "/sys/fs/bpf",
    "/sys/fs/pstore",
):
    if not os.path.exists(path):
        continue
    sys_checked += 1
    try:
        os.listdir(path)
        raise AssertionError(f"unexpectedly listed {path}")
    except OSError as exc:
        assert exc.errno in (errno.EACCES, errno.EPERM), f"{path}: expected EACCES/EPERM, got {exc}"
assert sys_checked > 0, "none of the expected /sys paths existed to verify"

# 3. /proc/sys/kernel/hostname write must be denied even inside UTS+userns
#    (EROFS when Docker mounts /proc/sys read-only, or EACCES/EPERM from AppArmor).
try:
    with open("/proc/sys/kernel/hostname", "w") as fh:
        fh.write("denied-host\n")
    raise AssertionError("unexpectedly wrote /proc/sys/kernel/hostname")
except OSError as exc:
    assert exc.errno in (errno.EACCES, errno.EPERM, errno.EROFS), f"hostname write: {exc}"

# 4. Inside a user+mount namespace (with CAP_SYS_ADMIN in child userns):
#    tmpfs mount succeeds, while ramfs (FS_USERNS_MOUNT in Linux!) and debugfs
#    are blocked by the narrowed AppArmor mount fstype allowlist.
libc = ctypes.CDLL(None, use_errno=True)
libc.mount.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_ulong, ctypes.c_char_p]
libc.umount2.argtypes = [ctypes.c_char_p, ctypes.c_int]

with tempfile.TemporaryDirectory(prefix="aa-mnt-") as mnt:
    mnt_b = mnt.encode()
    ctypes.set_errno(0)
    rc = libc.mount(b"none", mnt_b, b"tmpfs", 0, None)
    assert rc == 0, f"expected tmpfs mount to succeed, got rc={rc} err={ctypes.get_errno()}"
    assert libc.umount2(mnt_b, 0) == 0, f"umount2(tmpfs) failed: err={ctypes.get_errno()}"

    for fstype in (b"ramfs", b"debugfs"):
        ctypes.set_errno(0)
        rc = libc.mount(b"none", mnt_b, fstype, 0, None)
        err = ctypes.get_errno()
        if rc == 0:
            libc.umount2(mnt_b, 0)
            raise AssertionError(f"mount fstype={fstype.decode()} unexpectedly succeeded under AppArmor")
        assert err in (errno.EACCES, errno.EPERM), f"mount fstype={fstype.decode()}: expected EACCES/EPERM, got {err}"

print("APPARMOR_DENY_OK")
"""

APPARMOR_NET_ONLY_PY = r"""
import errno
import socket

for label, fam, typ, proto in [
    ("AF_PACKET", 17, socket.SOCK_RAW, 0),
    ("AF_INET_RAW", socket.AF_INET, socket.SOCK_RAW, 1),
    ("AF_ALG", 38, socket.SOCK_SEQPACKET, 0),
]:
    try:
        s = socket.socket(fam, typ, proto)
        s.close()
        raise AssertionError(f"{label} unexpectedly succeeded under AppArmor (seccomp=unconfined)")
    except OSError as exc:
        assert exc.errno in (errno.EACCES, errno.EPERM), f"{label}: expected EACCES/EPERM, got {exc}"
print("APPARMOR_NET_ONLY_OK")
"""


def _docker_supports_fuse(ref):
    return (
        os.path.exists("/dev/fuse")
        and docker("run", "--rm", "--device", "/dev/fuse", "--entrypoint", "true", ref, check=False).returncode == 0
    )


def _find_apparmor_parser():
    return shutil.which("apparmor_parser", path=f"/usr/sbin:/sbin:{os.environ.get('PATH', '')}")


def _apparmor_profile_usable(ref):
    return (
        docker(
            "run", "--rm", "--security-opt", f"apparmor={APPARMOR_PROFILE_NAME}",
            "--entrypoint", "true", ref, check=False,
        ).returncode == 0
    )


def _ensure_apparmor_profile_loaded(ref):
    """Ensure deploy/apparmor-scidesktop is loaded in the host kernel, or skip
    (or fail when SMOKE_REQUIRE_APPARMOR=1, as on Ubuntu CI runners).

    Does not invoke sudo implicitly on developer hosts; set SMOKE_LOAD_APPARMOR=1
    to allow passwordless `sudo -n apparmor_parser -r -W`, or load the profile
    explicitly beforehand (as CI does in _image-build.yml).
    """
    if os.environ.get("SMOKE_SKIP_APPARMOR_PROFILES") == "1":
        pytest.skip("AppArmor profile suite already verified in the dedicated pre-sysctl step")

    require = os.environ.get("SMOKE_REQUIRE_APPARMOR") == "1"

    def unavailable(reason):
        if require:
            pytest.fail(f"SMOKE_REQUIRE_APPARMOR=1 but AppArmor runtime test cannot run: {reason}")
        pytest.skip(reason)

    sec_opts = docker("info", "--format", "{{.SecurityOptions}}", check=False).stdout
    if "apparmor" not in sec_opts.lower():
        unavailable(f"Docker daemon lacks AppArmor support (SecurityOptions={sec_opts.strip() or 'none'})")

    if _apparmor_profile_usable(ref):
        return

    if not Path("/sys/kernel/security/apparmor").is_dir():
        unavailable("/sys/kernel/security/apparmor is absent on this host")

    parser = _find_apparmor_parser()
    if not parser:
        unavailable("apparmor_parser is not installed on this host")

    if os.geteuid() == 0:
        cmd = [parser, "-r", "-W", str(APPARMOR_PROFILE)]
    elif os.environ.get("SMOKE_LOAD_APPARMOR") == "1" and subprocess.run(["sudo", "-n", "true"], capture_output=True).returncode == 0:
        cmd = ["sudo", "-n", parser, "-r", "-W", str(APPARMOR_PROFILE)]
    else:
        unavailable(
            f"AppArmor profile {APPARMOR_PROFILE_NAME!r} is not loaded "
            f"(load with: sudo apparmor_parser -r -W {APPARMOR_PROFILE})"
        )

    load = subprocess.run(cmd, capture_output=True, text=True)
    if load.returncode != 0:
        unavailable(f"failed to load {APPARMOR_PROFILE}: {load.stderr.strip()}")
    if not _apparmor_profile_usable(ref):
        unavailable(f"loaded {APPARMOR_PROFILE}, but Docker still could not apply {APPARMOR_PROFILE_NAME!r}")


def _verify_core_services(s):
    """Verify JupyterLab, Desktop (Selkies/Xvfb/IceWM/PipeWire), Slurm, and baseline hardening."""
    assert s.out("awk '/^CapEff:/ { print $2 }' /proc/1/status", login=False) == "0000000000000000"
    assert s.out("awk '/^Seccomp:/ { print $2 }' /proc/1/status", login=False) == "2"
    assert jupyter_pid_has_no_new_privs(s)

    assert http(s, "/api")[0] == "200"
    assert http(s, "/lab")[0] == "200"
    assert http(s, "/api/metrics/v1")[0] == "200"

    assert http(s, "/desktop/", timeout=180)[0] == "200"
    for proc in ("Xvfb", "icewm", "pipewire"):
        assert s.exec("pgrep", "-x", proc).returncode == 0, f"{proc} not running under profile"
    assert external_ports(s) == "8888"

    s.out("/opt/slurm/bin/slurm-session wait", login=False)
    assert "idle" in s.out("sinfo -h -o '%t'", login=False).splitlines()
    assert s.sh("cvmfs2 --version && apptainer --version").returncode == 0


def _verify_apptainer_and_fuse(s, has_fuse):
    """Exercise unprivileged Apptainer across sandbox, overlay, contain/pid/net,
    underlay, and SIF/FUSE mounts."""
    assert s.exec("test", "-e", WARNING).returncode != 0, f"unexpected {WARNING} when userns should work"
    script = """
set -euo pipefail
sb=$(mktemp -d -u /tmp/sb-prof.XXXXXX)
sif="${sb}.sif"
cleanup() { chmod -R u+rwX "${sb}" 2>/dev/null || true; rm -rf "${sb}" "${sif}"; }
trap cleanup EXIT

apptainer build --sandbox "${sb}" "docker://${SMOKE_ALPINE}" >/tmp/prof-apptainer.log 2>&1
rel=$(apptainer exec "${sb}" cat /etc/alpine-release)
test -n "${rel}"
echo "SANDBOX_OK:${rel}"

apptainer exec --writable-tmpfs "${sb}" sh -c 'touch /overlay_ok && test -f /overlay_ok'
echo "OVERLAY_OK"

# Docker's default masked /proc submounts prevent mounting a fresh procfs in a
# nested unprivileged PID namespace (kernel fs_fully_visible() returns EPERM),
# so test isolated --contain/--net and --pid (--no-init --no-mount proc) separately.
hostnet=$(readlink /proc/self/ns/net)
apptainer exec --contain --net --network=none "${sb}" sh -c \
    'test -r /proc/self/status && test "$(readlink /proc/self/ns/net)" != "$1"' sh "${hostnet}"
echo "CONTAIN_NET_OK"

apptainer exec --contain --pid --no-init --no-mount proc "${sb}" sh -c 'test "$$" -eq 1'
echo "PID_OK"

apptainer exec --underlay "${sb}" cat /etc/alpine-release >/dev/null
echo "UNDERLAY_OK"

if [ "${HAS_FUSE}" = "1" ] && [ -c /dev/fuse ]; then
    apptainer build --force "${sif}" "${sb}" >>/tmp/prof-apptainer.log 2>&1
    apptainer exec "${sif}" cat /etc/alpine-release >/dev/null
    apptainer exec --writable-tmpfs "${sif}" sh -c 'touch /sif_overlay_ok && test -f /sif_overlay_ok'
    echo "FUSE_SIF_OK"
fi
"""
    run = s.exec(
        "bash", "-lc", script,
        env={"SMOKE_ALPINE": ALPINE, "HAS_FUSE": "1" if has_fuse else "0"},
    )
    out = run.stdout + run.stderr
    assert run.returncode == 0, f"Apptainer profile run failed:\n{out}\n{s.exec('tail', '-30', '/tmp/prof-apptainer.log').stdout}"
    for marker in ("SANDBOX_OK:", "OVERLAY_OK", "CONTAIN_NET_OK", "PID_OK", "UNDERLAY_OK"):
        assert marker in run.stdout, out
    if has_fuse:
        assert "FUSE_SIF_OK" in run.stdout, out


# --- Seccomp profile runtime suite (runs on both amd64 and arm64) ----------

@pytest.fixture(scope="module")
def seccomp_session(ref):
    has_fuse = _docker_supports_fuse(ref)
    opts = [
        "--cap-drop", "ALL",
        "--security-opt", "no-new-privileges:true",
        "--security-opt", f"seccomp={SECCOMP_PROFILE}",
        "--security-opt", "apparmor=unconfined",
    ]
    if has_fuse:
        opts += ["--device", "/dev/fuse"]
    s = Session(ref, cpus=2, memory="2g", shm_size="2g", options=opts)
    try:
        yield s.run(), has_fuse
    finally:
        s.remove()


def test_seccomp_jupyter_desktop_and_slurm_work(seccomp_session):
    s, _ = seccomp_session
    _verify_core_services(s)


def test_seccomp_allows_required_syscalls_and_blocks_high_risk_operations(seccomp_session):
    import json

    s, _ = seccomp_session
    run = s.exec("/opt/conda/bin/python3", "-c", SECCOMP_PROBE_PY, json.dumps(BLOCKED_SYSCALLS))
    assert run.returncode == 0 and "SECCOMP_PROBE_OK" in run.stdout, run.stdout + run.stderr


@needs_apptainer_pull
def test_seccomp_apptainer_and_fuse_work(seccomp_session):
    s, has_fuse = seccomp_session
    # Ubuntu 24.04+/26.04 kernels with apparmor_restrict_unprivileged_userns=1
    # confine unconfined processes on unshare(CLONE_NEWUSER), preventing
    # Apptainer's self-mapping unless kernel.apparmor_restrict_unprivileged_userns=0
    # or the scidesktop-apptainer AppArmor profile is applied (tested below).
    if s.exec("unshare", "-U", "-r", "true").returncode != 0:
        restrict = s.exec("cat", "/proc/sys/kernel/apparmor_restrict_unprivileged_userns").stdout.strip()
        if restrict == "1":
            pytest.skip(
                "host enforces kernel.apparmor_restrict_unprivileged_userns=1 under apparmor=unconfined; "
                "Apptainer under deploy/apparmor-scidesktop is verified by test_apparmor_apptainer_and_fuse_work"
            )
    _verify_apptainer_and_fuse(s, has_fuse)
    # Disallowed sockets must stay blocked even inside a user+network namespace
    # where the process holds CAP_NET_RAW and CAP_NET_ADMIN.
    net_deny = s.exec("unshare", "-U", "-n", "-r", "/opt/conda/bin/python3", "-c", USERNS_NET_DENY_PY)
    assert net_deny.returncode == 0 and "USERNS_NET_DENY_OK" in net_deny.stdout, net_deny.stdout + net_deny.stderr


def test_seccomp_clean_stop(seccomp_session):
    s, _ = seccomp_session
    assert s.stop() == 0


# --- Combined AppArmor + seccomp runtime suite (Ubuntu CI & AppArmor hosts) --

@pytest.fixture(scope="module")
def apparmor_session(ref):
    _ensure_apparmor_profile_loaded(ref)
    has_fuse = _docker_supports_fuse(ref)
    opts = [
        "--cap-drop", "ALL",
        "--security-opt", "no-new-privileges:true",
        "--security-opt", f"seccomp={SECCOMP_PROFILE}",
        "--security-opt", f"apparmor={APPARMOR_PROFILE_NAME}",
    ]
    if has_fuse:
        opts += ["--device", "/dev/fuse"]
    s = Session(ref, cpus=2, memory="2g", shm_size="2g", options=opts)
    try:
        yield s.run(), has_fuse
    finally:
        s.remove()


def test_apparmor_profile_active_and_services_work(apparmor_session):
    s, _ = apparmor_session
    label = s.out(
        "cat /proc/self/attr/apparmor/current 2>/dev/null || cat /proc/self/attr/current",
        login=False,
    )
    assert label.startswith(f"{APPARMOR_PROFILE_NAME} "), f"unexpected AppArmor label: {label!r}"
    assert "(enforce)" in label, f"AppArmor profile not in enforce mode: {label!r}"
    _verify_core_services(s)


def test_apparmor_enforces_mount_proc_sys_and_network_denials(apparmor_session, ref):
    s, _ = apparmor_session
    run = s.exec("unshare", "-U", "-m", "-n", "-u", "-r", "/opt/conda/bin/python3", "-c", APPARMOR_DENY_PY)
    assert run.returncode == 0 and "APPARMOR_DENY_OK" in run.stdout, run.stdout + run.stderr

    # Also verify AppArmor's own network allowlist independently of seccomp.
    net_only = docker(
        "run", "--rm",
        "--cap-drop", "ALL",
        "--security-opt", "no-new-privileges:true",
        "--security-opt", "seccomp=unconfined",
        "--security-opt", f"apparmor={APPARMOR_PROFILE_NAME}",
        "--entrypoint", "unshare",
        ref, "-U", "-n", "-r", "/opt/conda/bin/python3", "-c", APPARMOR_NET_ONLY_PY,
        check=False,
    )
    assert net_only.returncode == 0 and "APPARMOR_NET_ONLY_OK" in net_only.stdout, (
        net_only.stdout + net_only.stderr
    )


@needs_apptainer_pull
def test_apparmor_apptainer_and_fuse_work(apparmor_session):
    s, has_fuse = apparmor_session
    _verify_apptainer_and_fuse(s, has_fuse)


def test_apparmor_clean_stop(apparmor_session):
    s, _ = apparmor_session
    assert s.stop() == 0
