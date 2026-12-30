#!/bin/bash
# The component's own test: runs on the OS layer as the notebook user.
set -euo pipefail
session=/opt/slurm/bin/slurm-session
log=/tmp/slurm-session.log

[ "$(id -u)" != 0 ]
[ "$(stat -c '%U %a' /run/slurm /run/slurmctld)" = "$(printf '%s 775\n%s 775' "$(id -un)" "$(id -un)")" ]
[ "$(readlink /etc/slurm/slurm.conf)" = /run/slurm/conf/slurm.conf ]

# Ports of this test's own: on some builders the tests of several components
# run at once and share one network.
controller_port="$(shuf -i 20000-39999 -n 1)"
worker_port="$(( controller_port + 20000 ))"
export SCIDESKTOP_SLURM_PORTS="${controller_port},${worker_port}"

# The queue is sized from the container's limits, less the session's reserve.
CPU_LIMIT=1.5 MEM_LIMIT=$(( 2048 * 1048576 )) "${session}" run >"${log}" 2>&1 &
supervisor=$!
trap 'kill "${supervisor}" 2>/dev/null || true; cat "${log}"; tail -n 20 /run/slurm/log/*.log 2>/dev/null || true' ERR
"${session}" wait
grep -q "queue scidesktop: 2 CPUs, 1536 MB" "${log}"
[ "$(sinfo -h -o '%P %c %m %T')" = "scidesktop* 2 1536 idle" ]
[ "$(stat -c %a /run/slurm/conf/slurm.key)" = 600 ]

# Both daemons listen, on loopback only.
ports="$(printf ':%04X$|:%04X$' "${controller_port}" "${worker_port}")"
listening="$(awk 'NR > 1 && $4 == "0A" { print $2 }' /proc/net/tcp /proc/net/tcp6 | grep -E "${ports}" | sort -u)"
[ "$(wc -l <<<"${listening}")" = 2 ]
if grep -v -E '^(0100007F|00000000000000000000000001000000):' <<<"${listening}"; then
    echo "a Slurm daemon listens beyond loopback" >&2
    exit 1
fi

# A batch job runs to completion as the notebook user, with a step in it,
# and a job does not inherit the daemons' preloaded library.
cd /tmp
cat > job.sh <<'JOB'
#!/bin/bash
echo "user=$(id -un) cpus=${SLURM_CPUS_ON_NODE} preload=[${LD_PRELOAD:-}]"
srun --ntasks=1 echo step-ran
JOB
job="$(sbatch --parsable --output=/tmp/job-%j.out job.sh)"
for _ in $(seq 60); do
    state="$(scontrol show job "${job}" | grep -o 'JobState=[A-Z]*')"
    case "${state}" in JobState=COMPLETED|JobState=FAILED|JobState=CANCELLED) break ;; esac
    sleep 1
done
[ "${state}" = JobState=COMPLETED ]
[ "$(cat "/tmp/job-${job}.out")" = "$(printf 'user=%s cpus=1 preload=[]\nstep-ran' "$(id -un)")" ]
[ "$(srun --ntasks=1 echo interactive)" = interactive ]

# MPI steps get PMIx, output comes as YAML, and srun knows --x11 (which
# needs a DISPLAY to forward, and a site cluster with PrologFlags=X11).
[ "$(srun --mpi=pmix --ntasks=1 printenv PMIX_RANK)" = 0 ]
sinfo --yaml | grep '^%YAML' >/dev/null
(unset DISPLAY; srun --x11 --ntasks=1 true 2>&1 || true) | grep -q 'No DISPLAY variable set'

# SIGTERM stops the worker, then the controller, and the supervisor exits.
kill -TERM "${supervisor}"
wait "${supervisor}"
grep -qx '\[slurm\] stopped' "${log}"
if pgrep -x slurmd >/dev/null || pgrep -x slurmctld >/dev/null; then
    echo "a Slurm daemon outlived its supervisor" >&2
    exit 1
fi
trap - ERR

# The start hook leaves a session alone that says no, or has a cluster.
hook=/usr/local/bin/before-notebook.d/50-slurm.sh
[ -z "$(SCIDESKTOP_SLURM=no bash -c ". ${hook}; echo \"\${SCIDESKTOP_SLURM_SUPERVISOR_PID:-}\"")" ]
SLURM_CONF=/etc/hpc/slurm.conf bash -c ". ${hook}" | grep -q "using that cluster"

test -r /opt/slurm/share/licenses/slurm/COPYING
test -r /opt/slurm/share/licenses/slurm/LICENSE.OpenSSL
for pkg in libjwt libjansson libb64 libmunge; do
    compgen -G "/opt/slurm/share/licenses/${pkg}*/copyright" >/dev/null
done

# A MUNGE site cluster's configuration (SLURM_CONF), with SlurmUser=slurm and
# PrologFlags=X11, parses and loads the MUNGE plugins.
site_conf="$(mktemp)"
cat > "${site_conf}" <<'CONF'
ClusterName=external
SlurmctldHost=localhost
SlurmUser=slurm
AuthType=auth/munge
CredType=cred/munge
PrologFlags=X11
NodeName=n1
PartitionName=p1 Nodes=n1 Default=YES State=UP
CONF
SLURM_CONF="${site_conf}" srun --mpi=list >/dev/null
rm -f "${site_conf}"

# PID-file parsing handles missing trailing newlines, produces no stderr on
# missing files, and rejects empty, malformed, or multiline PID files without
# signalling even a matching-basename process.
pid_dir="$(mktemp -d)"
sleep 30 &
dummy_pid=$!
trap 'kill "${dummy_pid}" 2>/dev/null || true; rm -rf "${pid_dir}"' EXIT
printf '%s' "${dummy_pid}" > "${pid_dir}/no-nl.pid"
: > "${pid_dir}/empty.pid"
printf 'not-a-pid\n' > "${pid_dir}/bad.pid"
printf '%s\n%s\n' "${dummy_pid}" "999999" > "${pid_dir}/multi.pid"
printf '%s\n\n' "${dummy_pid}" > "${pid_dir}/blankline.pid"
bash -ec '
    # Source only the function definitions from slurm-session.
    eval "$(sed "/^case \"\${1:-}\" in/,\$d" "$1")"
    alive "$2/no-nl.pid"
    for bad in empty bad multi blankline missing; do
        err_out="$(alive "$2/${bad}.pid" 2>&1 && echo UNEXPECTED_ALIVE || true)"
        [ -z "${err_out}" ]
    done
    # Missing PID file produces zero stderr from stop().
    err_out="$(stop "$2/missing.pid" 2>&1)"
    [ -z "${err_out}" ]
    # Malformed/multiline PID files with matching basename (sleep.pid) must NOT signal sleep.
    for bad in empty bad multi blankline; do
        cp "$2/${bad}.pid" "$2/sleep.pid"
        stop "$2/sleep.pid"
        kill -0 "$3"
    done
    # Valid PID without trailing newline stops the matching process.
    cp "$2/no-nl.pid" "$2/sleep.pid"
    stop "$2/sleep.pid"
    if kill -0 "$3" 2>/dev/null; then exit 1; fi
' _ "${session}" "${pid_dir}" "${dummy_pid}"
wait "${dummy_pid}" 2>/dev/null || true
rm -rf "${pid_dir}"
trap - EXIT

# Nothing root-owned is writable by group or others.
if find /opt/slurm /etc/slurm /usr/local/bin/before-notebook.d/50-slurm.sh /etc/scidesktop/jupyter_server_config.d/slurm.py ! -type l -perm /022 -print | grep .; then
    echo "bad permissions on the files above" >&2
    exit 1
fi
echo "slurm: a job ran as $(id -un) on a loopback-only queue"
